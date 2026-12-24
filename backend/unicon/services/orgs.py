"""Making an org, changing its description and display name, and reading them.

The org is made at the git host under its key, so a rename never moves it. A name
is refused when the git host has a person or an org called that, so a workflow
named `<owner>/<name>` means one owner.
"""

from dataclasses import dataclass

from unicon.domain.errors import Conflict, Forbidden, InvalidName, NotFound, OrgChanged, PortError
from unicon.domain.ids import OrgId
from unicon.domain.names import Named, OrgProfile, validate_org_name
from unicon.domain.roles import Role, Scope, holds
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import locks, making, names
from unicon.services.access import Organiser
from unicon.services.may import OrgMay, at_org

log = get_logger(__name__)

DISPLAY_NAME_MAX = 100


@dataclass(frozen=True, slots=True)
class Org:
    """An org as its organisers read it."""

    display_name: str | None
    description: str
    may: OrgMay


@action
async def create(ctx: Context, session: Session, name: str, *, description: str) -> Named:
    """The signed-in user becomes its first admin."""
    if not ctx.settings.org_creation_open:
        raise Forbidden(
            "This Unicon does not let people make orgs. Ask whoever runs it to make one for you."
        )
    org = await _reserve(ctx, name)
    await _make(ctx, org, description=description, admin=session.user_id)
    log.info("orgs.created", org=org, user_id=session.user_id)
    return Named(org, name)


@action
async def create_by_operator(
    ctx: Context, name: str, *, description: str, admin_username: str
) -> Named:
    """Make the org whatever the setting says, with the named user as admin."""
    try:
        admin = await ctx.adapters.identity.find_user_by_username(admin_username)
    except NotFound as exc:
        raise NotFound(f"There is no user called {admin_username!r}.") from exc
    org = await _reserve(ctx, name)
    await _make(ctx, org, description=description, admin=admin.id)
    log.info("orgs.created", org=org, user_id=admin.id)
    return Named(org, name)


async def _make(ctx: Context, org: OrgId, *, description: str, admin: int) -> None:
    """What the steps made at the git host is removed again if the request fails."""
    made = making.undo_on_rollback(ctx, "orgs", org=org)
    try:
        await _steps(ctx, org, made, description=description, admin=admin)
    except PortError as exc:
        raise making.failure(exc, "orgs.step_failed", org=org) from None


async def _steps(
    ctx: Context, org: OrgId, made: making.Made, *, description: str, admin: int
) -> None:
    """Removing the org takes its roles, labels and the admin's role along."""
    await ctx.adapters.orgs.create_org(org, description=description)
    made.add("org", org, lambda: ctx.adapters.orgs.delete_org(org))
    await ctx.adapters.orgs.create_roles(org)
    await ctx.adapters.orgs.create_thread_labels(org)
    await ctx.adapters.orgs.grant_role(admin, Scope(org), Role.ADMIN)


@action
async def update(
    ctx: Context,
    organiser: Organiser,
    org: OrgId,
    *,
    description: str,
    display_name: str | None = None,
    seen: OrgProfile,
) -> None:
    """`OrgChanged` when they are no longer `seen`, what the admin was shown,
    unless they are already what was sent. Done as the platform account: the
    git host lets only an owner change them, and the platform account is the
    one owner.
    """
    if not holds(organiser.grants, Scope(org), Role.ADMIN):
        named = organiser.scope if organiser.scope == Scope(org) else Scope(org)
        raise Forbidden(
            f"This needs the admin role at {named.name}. Ask an admin of {named.name} if you "
            "need it."
        )
    if display_name is not None and len(display_name) > DISPLAY_NAME_MAX:
        raise InvalidName(
            f"An org's display name can be at most {DISPLAY_NAME_MAX} characters. "
            "Choose a shorter one."
        )
    # Changes to one org take turns, since each reads it before it writes.
    await locks.hold(ctx, locks.Lock.ORG_PROFILE, org)
    now = await ctx.adapters.orgs.read_org(org)
    wanted = now.display_name if display_name is None else display_name or None
    if now == OrgProfile(wanted, description):
        return
    if now != seen:
        raise OrgChanged(
            "Someone changed the org's display name or description after you opened this page. "
            "Look at what they are now, then save yours again if they should still change.",
            now={"display_name": now.display_name, "description": now.description},
        )
    await ctx.adapters.orgs.update_org(org, description=description, display_name=display_name)
    log.info("orgs.updated", org=org, user_id=organiser.user.id)


@action
async def read(ctx: Context, organiser: Organiser, org: OrgId) -> Org:
    """For an organiser holding any role in the org or in anything in it."""
    if not any(grant.scope.org == org for grant in organiser.grants):
        named = organiser.scope if organiser.scope == Scope(org) else Scope(org)
        raise Forbidden(
            f"This needs a role in {named.name}. Ask an admin of {named.name} if you need one."
        )
    profile = await ctx.adapters.orgs.read_org(org)
    return Org(profile.display_name, profile.description, at_org(organiser.grants, Scope(org)))


async def _reserve(ctx: Context, name: str) -> OrgId:
    """`Conflict` when another org has the name, or a person or an org at
    the git host is called that.
    """
    validate_org_name(name)
    if await names.org_id(ctx, name) is not None:
        raise Conflict(f"The name {name!r} is taken. Choose another.")
    if await ctx.adapters.orgs.name_taken(name):
        raise Conflict(
            f"The name {name!r} is already used by an account or an org. Choose another."
        )
    return await names.reserve_org(ctx, name)

"""Who may do what. A request reads a person's roles once, in the
route's guard (`organiser`); the action it then calls checks the `Organiser`
it is given (`require`) and reads none.
"""

from dataclasses import dataclass, field

from unicon.domain.errors import Forbidden, NotFound, SessionExpired
from unicon.domain.identity import AsUser, User
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.roles import (
    Role,
    RoleGrant,
    Scope,
    ScopeKind,
    contest_scope,
    holds,
    task_id_of,
)
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import names, sessions

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Organiser:
    """The identity carries their credential and is kept out of `repr`."""

    user: User
    grants: tuple[RoleGrant, ...]
    scope: Scope
    role: Role
    identity: AsUser = field(repr=False)


@action
async def organiser(ctx: Context, session: Session, scope: Scope, role: Role) -> Organiser:
    """Counts roles inherited from broader scopes and higher roles."""
    grants, identity = await _roles(ctx, session)
    if not holds(grants, scope, role):
        log.info("access.refused", user_id=session.user_id, scope=scope.path, role=role.value)
        raise Forbidden(
            f"This needs the {role.value} role at {scope.name}. Ask an admin of {scope.name} "
            "if you need it."
        )
    return Organiser(
        user=User(id=session.user_id, username=session.username),
        grants=grants,
        scope=scope,
        role=role,
        identity=identity,
    )


async def _roles(ctx: Context, session: Session) -> tuple[tuple[RoleGrant, ...], AsUser]:
    """`SessionExpired` once the git host refuses the credential."""
    try:
        credential = await sessions.credential_for(ctx, session.id)
        await ctx.let_go()
        identity = AsUser(session.user_id, credential)
        return await ctx.adapters.orgs.roles_of(identity), identity
    except Forbidden as exc:
        log.warning("access.credential_refused", user_id=session.user_id)
        sessions.revoke_at_end(ctx, session.id)
        raise SessionExpired("Your session has ended. Sign in again.") from exc


@action
async def holder_at(
    ctx: Context, session: Session, org: str, contest: str | None = None
) -> Organiser | None:
    """The person as an observer there, or of the first place in it where
    they hold a role, for a list of what they hold a role in. None when they
    hold none, or when part of the address is missing and they do not observe
    the part above it (`NotFound` when they do).
    """
    found, missing = await names.deepest(ctx, org, contest)
    grants, identity = await _roles(ctx, session)
    if missing is not None:
        if found is not None and holds(grants, found, Role.OBSERVER):
            raise NotFound(f"There is no {missing}.")
        return None
    assert found is not None
    if holds(grants, found, Role.OBSERVER):
        scope = found
    else:
        held = next((grant.scope for grant in grants if found.covers(grant.scope)), None)
        if held is None:
            return None
        scope = held
    return Organiser(
        user=User(id=session.user_id, username=session.username),
        grants=grants,
        scope=scope,
        role=Role.OBSERVER,
        identity=identity,
    )


def observed_in(organiser: Organiser, contest: ContestId) -> frozenset[TaskId] | None:
    """None means every task, for an observer of the contest or above."""
    scope = contest_scope(contest)
    if holds(organiser.grants, scope, Role.OBSERVER):
        return None
    return frozenset(
        task_id_of(grant.scope)
        for grant in organiser.grants
        if grant.scope.kind is ScopeKind.TASK
        and (grant.scope.org, grant.scope.contest) == (scope.org, scope.contest)
    )


@action
async def organiser_at(
    ctx: Context,
    session: Session,
    role: Role,
    org: str,
    contest: str | None = None,
    task: str | None = None,
) -> Organiser:
    """`organiser` at the scope the names name. A missing part is `NotFound`
    only to someone holding the role above it, and `Forbidden` otherwise, so
    nobody learns which contests or tasks exist from a route they may not use.
    """
    found, missing = await names.deepest(ctx, org, contest, task)
    if missing is None:
        assert found is not None
        return await organiser(ctx, session, found, role)
    address = "/".join(part for part in (org, contest, task) if part is not None)
    refused = Forbidden(
        f"This needs the {role.value} role at {address}. Ask an admin of {address} if you need it."
    )
    if found is None:
        raise refused
    try:
        await organiser(ctx, session, found, role)
    except Forbidden:
        raise refused from None
    raise NotFound(f"There is no {missing}.")


def require(organiser: Organiser, scope: Scope, role: Role) -> None:
    """The scope is named as the organiser's address named it when it is that one."""
    refused = refusal(organiser, scope, role)
    if refused is not None:
        raise refused


def refusal(organiser: Organiser, scope: Scope, role: Role) -> Forbidden | None:
    """What `require` refuses with, for a flag that says why a button is off."""
    if holds(organiser.grants, scope, role):
        return None
    named = organiser.scope if scope == organiser.scope else scope
    return Forbidden(
        f"This needs the {role.value} role at {named.name}. Ask an admin of {named.name} "
        "if you need it."
    )

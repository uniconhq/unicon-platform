"""Who holds a role at a scope, and changing that.

A person holds at most one role directly at a scope, so granting a different
one moves them: the new role is granted first and the old one revoked after,
so they never pass through holding nothing. Every rule is checked before
anything is written, so a refusal leaves nothing half made.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select

from unicon.db.tables import Contestant, ContestantMember
from unicon.domain.contestants import MemberStatus
from unicon.domain.errors import ContestantConflict, Forbidden, NotFound, SoleAdmin
from unicon.domain.identity import User
from unicon.domain.ids import ContestId
from unicon.domain.names import ScopeNames
from unicon.domain.registration import REGISTERED
from unicon.domain.roles import (
    RANK,
    Role,
    RoleGrant,
    Scope,
    ScopeKind,
    contest_id_of,
    contest_id_prefix,
    contest_scope,
    holds,
    place_of,
)
from unicon.domain.roles import Abilities as Abilities
from unicon.domain.roles import abilities as abilities
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import locks, names
from unicon.services.access import Organiser, require

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Holder:
    """`at` is where the role is held directly: that scope or a broader one.
    A person holding one role at two scopes is shown at the broader.
    """

    user: User
    role: Role
    at: Scope
    at_names: ScopeNames
    may_change: bool = False


def may_change(grants: Iterable[RoleGrant], scope: Scope, role: Role) -> bool:
    """A manager may, and only an admin for admin."""
    return holds(grants, scope, Role.MANAGER) and (
        role is not Role.ADMIN or holds(grants, scope, Role.ADMIN)
    )


@action
async def holders(ctx: Context, organiser: Organiser, scope: Scope) -> tuple[Holder, ...]:
    """Each person once with the highest role they hold there, highest
    first. `may_change` is only for a role held here, not above, since
    `revoke` acts only on those.
    """
    require(organiser, scope, Role.OBSERVER)
    lineage = scope.lineage()
    named = await names.scopes_named(ctx, lineage)
    found: dict[int, Holder] = {}
    for at in lineage:
        for role in Role:
            for user in await ctx.adapters.orgs.holders_of(at, role):
                held = found.get(user.id)
                if held is None or RANK[role] > RANK[held.role]:
                    found[user.id] = Holder(
                        user=user,
                        role=role,
                        at=at,
                        at_names=named[at],
                        may_change=at == scope and may_change(organiser.grants, scope, role),
                    )
    return tuple(
        sorted(
            found.values(), key=lambda holder: (-RANK[holder.role], holder.user.username.lower())
        )
    )


@action
async def grant(
    ctx: Context, organiser: Organiser, scope: Scope, username: str, role: Role
) -> None:
    """Moves them from any other role they hold directly there. Needs admin
    to grant admin or to move an admin to a lower role.
    """
    require(organiser, scope, Role.MANAGER)
    if role is Role.ADMIN:
        _require_admin(organiser, scope, "grant admin")
    await one_change_at_a_time(ctx, scope.org)
    await require_scope(ctx, scope)
    user = await person_named(ctx, username)
    held = _direct(await ctx.adapters.orgs.roles_of_user(user.id), scope)
    if held == {role}:
        return
    replaced = held - {role}
    if Role.ADMIN in replaced:
        _require_admin(organiser, scope, "demote an admin")
        await _refuse_if_last_admin(ctx, user.id, scope)
    await refuse_if_contestant(ctx, user, scope)
    if role not in held:
        await ctx.adapters.orgs.grant_role(user.id, scope, role)
        _logged("roles.granted", organiser, user.id, scope, role)
    for old in sorted(replaced, key=RANK.__getitem__):
        await ctx.adapters.orgs.revoke_role(user.id, scope, old)
        _logged("roles.revoked", organiser, user.id, scope, old)


@action
async def revoke(ctx: Context, organiser: Organiser, scope: Scope, user_id: int) -> None:
    """Take away every role the user holds directly at the scope."""
    require(organiser, scope, Role.MANAGER)
    await one_change_at_a_time(ctx, scope.org)
    await require_scope(ctx, scope)
    held = _direct(await ctx.adapters.orgs.roles_of_user(user_id), scope)
    if Role.ADMIN in held:
        _require_admin(organiser, scope, "remove an admin")
        await _refuse_if_last_admin(ctx, user_id, scope)
    for role in sorted(held, key=RANK.__getitem__):
        await ctx.adapters.orgs.revoke_role(user_id, scope, role)
        _logged("roles.revoked", organiser, user_id, scope, role)


async def grant_invited(
    ctx: Context, inviter_id: int, scope: Scope, user: User, role: Role, *, invite: str
) -> None:
    """Only while the inviter may still grant it. An invite never lowers a
    role. Run under the org's lock, which the caller holds.
    """
    await one_change_at_a_time(ctx, scope.org)
    await refuse_unless_may_grant(
        ctx, inviter_id, scope, Role.ADMIN if role is Role.ADMIN else Role.MANAGER
    )
    await require_scope(ctx, scope)
    grants = await ctx.adapters.orgs.roles_of_user(user.id)
    direct = _direct(grants, scope)
    if holds(grants, scope, role) and role not in direct:
        return
    replaced = {held for held in direct if RANK[held] < RANK[role]}
    if role in direct:
        # A grant whose revoke failed last time: finish the move.
        for old in sorted(replaced, key=RANK.__getitem__):
            await ctx.adapters.orgs.revoke_role(user.id, scope, old)
        return
    replaced = direct - {role}
    await refuse_if_contestant(ctx, user, scope)
    await ctx.adapters.orgs.grant_role(user.id, scope, role)
    log.info(
        "roles.granted",
        user_id=user.id,
        by_user_id=inviter_id,
        scope=scope.path,
        role=role.value,
        invite=invite,
    )
    for old in sorted(replaced, key=RANK.__getitem__):
        await ctx.adapters.orgs.revoke_role(user.id, scope, old)
        log.info(
            "roles.revoked",
            user_id=user.id,
            by_user_id=inviter_id,
            scope=scope.path,
            role=old.value,
        )


async def refuse_unless_may_grant(ctx: Context, user_id: int, scope: Scope, least: Role) -> None:
    """Read live; someone whose account is gone holds nothing."""
    try:
        held = await ctx.adapters.orgs.roles_of_user(user_id)
    except NotFound:
        held = ()
    if not holds(held, scope, least):
        raise Forbidden(
            "Whoever sent this invite can no longer give what it offers. Ask the organisers for a "
            "new one."
        )


async def one_change_at_a_time(ctx: Context, org: str) -> None:
    """Hold the org's lock until this unit of work ends. The checks read the
    git host and the writes follow, so without it two changes at once could
    each pass on what the other is about to undo, such as two admins
    stepping down together. Deleting an account takes it too.
    """
    await locks.hold(ctx, locks.Lock.ROLES, org)


async def holds_role_in_contest(ctx: Context, user_id: int, contest: ContestId) -> bool:
    """What refuses their registering in it: nobody is an organiser and a
    contestant of one contest.
    """
    return reaches(await ctx.adapters.orgs.roles_of_user(user_id), contest_scope(contest))


def reaches(grants: Iterable[RoleGrant], scope: Scope) -> bool:
    """Whether any of the grants is held at the scope, above it or inside it."""
    return any(grant.scope.covers(scope) or scope.covers(grant.scope) for grant in grants)


async def admins_of(ctx: Context, scope: Scope, *, leaving: int | None = None) -> set[int]:
    """Counts admins of broader scopes, so a contest's only admin may step
    down while an org admin stands. `leaving` drops that user's direct admin.
    """
    admins: set[int] = set()
    for at in scope.lineage():
        admins.update(
            user.id
            for user in await ctx.adapters.orgs.holders_of(at, Role.ADMIN)
            if not (at == scope and user.id == leaving)
        )
    return admins


def sole_admin(scopes: Iterable[Scope], detail: str) -> SoleAdmin:
    return SoleAdmin(
        detail, scopes=[{"kind": scope.kind.value, "name": scope.name} for scope in scopes]
    )


def _require_admin(organiser: Organiser, scope: Scope, doing: str) -> None:
    if not may_change(organiser.grants, scope, Role.ADMIN):
        raise Forbidden(f"Only an admin of {scope.name} can {doing} there.")


async def require_scope(ctx: Context, scope: Scope) -> None:
    if scope.kind is not ScopeKind.ORG and not await ctx.adapters.content.exists(place_of(scope)):
        raise NotFound(f"There is no {scope.kind.value} {scope.name}.")


async def person_named(ctx: Context, username: str) -> User:
    try:
        return await ctx.adapters.identity.find_user_by_username(username)
    except NotFound as exc:
        raise NotFound(f"There is no user called {username!r}.") from exc


def _direct(grants: tuple[RoleGrant, ...], scope: Scope) -> set[Role]:
    return {grant.role for grant in grants if grant.scope == scope}


async def _refuse_if_last_admin(ctx: Context, user_id: int, scope: Scope) -> None:
    if not await admins_of(ctx, scope, leaving=user_id):
        raise sole_admin(
            [scope],
            f"{scope.name} would have no admin left. Make someone else an admin there first.",
        )


async def refuse_if_contestant(ctx: Context, user: User, scope: Scope) -> None:
    statement = (
        select(Contestant.contest_id)
        .join(ContestantMember, ContestantMember.contestant_id == Contestant.id)
        .where(
            ContestantMember.user_id == user.id,
            ContestantMember.status == MemberStatus.MEMBER,
            Contestant.status.in_(REGISTERED),
        )
    )
    if scope.kind is ScopeKind.ORG:
        statement = statement.where(
            Contestant.contest_id.startswith(contest_id_prefix(scope.org), autoescape=True)
        )
    else:
        statement = statement.where(Contestant.contest_id == contest_id_of(scope))
    contests = sorted((await ctx.db.execute(statement)).scalars())
    if contests:
        where = await names.places_named(ctx, contests)
        named = sorted(where[contest].path if contest in where else contest for contest in contests)
        raise ContestantConflict(
            f"{user.username} has entered {', '.join(named)}, so they cannot also have a "
            f"role at {scope.name}.",
            contests=named,
        )


def _logged(event: str, organiser: Organiser, user_id: int, scope: Scope, role: Role) -> None:
    log.info(
        event, user_id=user_id, by_user_id=organiser.user.id, scope=scope.path, role=role.value
    )

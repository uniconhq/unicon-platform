"""Who a session belongs to and which roles they hold; the roles are read
live and never stored. `current` runs before every route's action, ends the
session of an account that is off, and keeps the session's credential fresh.
"""

import uuid
from dataclasses import dataclass, replace

from unicon.domain.errors import Forbidden, NotFound, PortError, SessionExpired, Unavailable
from unicon.domain.identity import AsUser, User
from unicon.domain.names import ScopeNames
from unicon.domain.roles import HeldRole
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import ActionSetup, Context
from unicon.runtime.held import setup_or_held
from unicon.services import names, sessions, users, workflows

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Me:
    """The signed-in user and their roles at every scope, with where each is
    held by name. `degraded` is set when the host did not answer and the
    identity comes from the session alone.
    """

    user: User
    roles: tuple[HeldRole, ...]
    degraded: bool
    orgs: tuple[str, ...]
    workflow_owners: tuple[str, ...]
    contests: tuple[ScopeNames, ...] = ()
    tasks: tuple[ScopeNames, ...] = ()


@action
async def whoami(ctx: Context, session: Session) -> Me:
    try:
        credential = await sessions.credential_for(ctx, session.id)
        await ctx.let_go()
        user = await ctx.adapters.identity.user_of(credential)
    except Forbidden as exc:
        log.warning("identity.credential_refused", user_id=session.user_id)
        sessions.revoke_at_end(ctx, session.id)
        raise SessionExpired("Your session has ended. Sign in again.") from exc
    except Unavailable:
        user = User(id=session.user_id, username=session.username)
        return Me(user, (), True, (), tuple(workflows.owners((), user.username, ())))
    try:
        roles = await ctx.adapters.orgs.roles_of(AsUser(user.id, credential))
    except Unavailable:
        return Me(user, (), True, (), tuple(workflows.owners((), user.username, ())))
    held = await names.held_roles(ctx, roles)
    orgs = {each.scope.org: each.names.org for each in held}
    contests = {
        ScopeNames(each.names.org, each.names.contest) for each in held if each.names.contest
    }
    tasks = {each.names for each in held if each.names.task}
    return Me(
        user,
        held,
        False,
        orgs=tuple(sorted(set(orgs.values()))),
        workflow_owners=tuple(workflows.owners(roles, user.username, orgs.items())),
        contests=tuple(sorted(contests, key=lambda each: each.path)),
        tasks=tuple(sorted(tasks, key=lambda each: each.path)),
    )


async def current(session_id: uuid.UUID, *, setup: ActionSetup | None = None) -> Session:
    """The session behind an id, checked, with its credential refreshed when
    close to expiry. The host is asked while no transaction is open, so
    neither call waits on the pool while holding a connection from it.
    """
    on = setup_or_held(setup)
    session, due = await _checked(on, session_id)
    session = await _with_account(on, session)
    if due:
        await sessions.keep_fresh(on, session_id)
    return session


@action
async def _checked(ctx: Context, session_id: uuid.UUID) -> tuple[Session, bool]:
    return await sessions.check(ctx, session_id)


async def _with_account(setup: ActionSetup, session: Session) -> Session:
    """An account turned off or deleted at the git host itself ends like one
    its owner deactivates here: every session of theirs with it. The host
    would go on answering the platform about them, and renewing their
    credential. A host that does not answer turns nobody away.
    """
    try:
        user = await setup.adapters.identity.find_user(session.user_id)
    except NotFound:
        user = None
    except PortError as exc:
        log.warning("identity.account_unread", user_id=session.user_id, detail=exc.detail)
        return session
    if user is None or not user.active:
        await _sign_out_everywhere(setup, session.user_id)
        raise SessionExpired("Your session has ended. Sign in again.")
    return replace(session, username_now=user.username)


@action
async def _sign_out_everywhere(ctx: Context, user_id: int) -> None:
    await sessions.revoke_all(ctx, user_id)
    users.forget(ctx, user_id)
    log.info("identity.account_off", user_id=user_id)

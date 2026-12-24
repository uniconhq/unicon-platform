"""Making an account when sign-up is closed, and deactivating or deleting one.

Delete stops at the first refusal: a scope left without an admin, or a
workflow the person owns, which tasks may pin. Deactivate and delete need a
fresh sign-in.
"""

from unicon.domain.errors import (
    FreshSignInRequired,
    InvalidName,
    WorkflowOwner,
)
from unicon.domain.identity import AsUser, User
from unicon.domain.roles import Role, RoleGrant
from unicon.domain.sessions import Session, is_fresh
from unicon.log import get_logger
from unicon.port import Adapters
from unicon.runtime.actions import action
from unicon.runtime.context import AfterRollback, Context
from unicon.services import contestants, invites, names, roles, sessions, users
from unicon.services.passwords import new_password

log = get_logger(__name__)


@action
async def create(ctx: Context, username: str, *, email: str) -> tuple[User, str]:
    """The first password is shown once and must be changed at the first sign-in."""
    if not username.strip():
        raise InvalidName("Give a username.")
    password = new_password()
    user = await ctx.adapters.identity.create_user(
        username, email, password, must_change_password=True
    )
    log.info("account.created", user_id=user.id, username=user.username)
    return user, password


@action
async def deactivate(ctx: Context, session: Session) -> None:
    _require_fresh(ctx, session)
    await sessions.revoke_all(ctx, session.user_id)
    await ctx.adapters.identity.deactivate_user(session.user_id)
    users.forget(ctx, session.user_id)
    log.info("account.deactivated", user_id=session.user_id)


@action
async def delete(ctx: Context, session: Session) -> None:
    _require_fresh(ctx, session)
    credential = await sessions.credential_for(ctx, session.id)
    grants = await ctx.adapters.orgs.roles_of(AsUser(session.user_id, credential))
    for org in sorted({grant.scope.org for grant in grants}):
        await roles.one_change_at_a_time(ctx, org)
    await _refuse_if_sole_admin(ctx, session.user_id, grants)
    await _refuse_if_owning_workflows(ctx.adapters, session.user_id)
    await sessions.revoke_all(ctx, session.user_id)
    await invites.forget_person(ctx, session.user_id)
    await contestants.forget_person(ctx, session.user_id)
    for grant in grants:
        await ctx.adapters.orgs.revoke_role(session.user_id, grant.scope, grant.role)
        # The git host refuses to delete someone who still holds a role, so the
        # roles go first; if the delete then fails, they are given back.
        ctx.after_rollback(_give_back(ctx, session.user_id, grant))
    await ctx.adapters.identity.delete_user(session.user_id)
    users.forget(ctx, session.user_id)
    log.info("account.deleted", user_id=session.user_id)


def _give_back(ctx: Context, user_id: int, grant: RoleGrant) -> AfterRollback:
    async def give_back() -> None:
        await ctx.adapters.orgs.grant_role(user_id, grant.scope, grant.role)

    return give_back


def _require_fresh(ctx: Context, session: Session) -> None:
    if not is_fresh(session.created_at, ctx.now, ctx.settings.fresh_sign_in_window):
        raise FreshSignInRequired(
            "Sign in again to change your account: a change to an account needs a recent sign-in."
        )


async def _refuse_if_sole_admin(ctx: Context, user_id: int, grants: tuple[RoleGrant, ...]) -> None:
    alone = [
        await names.labelled(ctx, grant.scope)
        for grant in grants
        if grant.role is Role.ADMIN and await roles.admins_of(ctx, grant.scope) == {user_id}
    ]
    if alone:
        raise roles.sole_admin(
            alone,
            "You are the only admin of these. Make someone else an admin of each first.",
        )


async def _refuse_if_owning_workflows(adapters: Adapters, user_id: int) -> None:
    owned = [
        f"{workflow.owner}/{workflow.name}"
        for workflow in await adapters.workflows.workflows_owned_by(user_id)
    ]
    if owned:
        raise WorkflowOwner(
            "Tasks may be using these workflows, so an account that owns them cannot be deleted.",
            workflows=owned,
        )

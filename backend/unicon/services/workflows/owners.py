"""Who may write workflows where: a person in their own name, a manager of an
org in the org's.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from unicon.domain.errors import Forbidden, InvalidName, NotFound, PortError
from unicon.domain.identity import AsUser
from unicon.domain.ids import OrgId, WorkflowId
from unicon.domain.names import validate_name
from unicon.domain.roles import Role, RoleGrant, Scope, holds
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import access, making, names, sessions, users

log = get_logger(__name__)

WRITER = Role.MANAGER


@dataclass(frozen=True, slots=True)
class Writer:
    """`label` is the owner as people call it, `at_forgejo` as Forgejo files
    it: an org's key or the username.
    """

    label: str
    identity: AsUser
    at_forgejo: str


def owners(
    grants: Iterable[RoleGrant], username: str, orgs: Iterable[tuple[str, str]]
) -> list[str]:
    """Their own username unless it cannot name one, and each org where
    they hold `WRITER` at the org itself.
    """
    held = tuple(grants)
    try:
        own = [own_label(username)]
    except InvalidName:
        own = []
    return [
        *own,
        *sorted({name for key, name in orgs if holds(held, Scope(OrgId(key)), WRITER)}),
    ]


async def writer_at(ctx: Context, session: Session, owner: str) -> Writer:
    """`Forbidden` in the same words whether or not there is such an org, so
    nobody learns which orgs exist.
    """
    org = await names.org_id(ctx, owner)
    if org is not None:
        organiser = await access.organiser(ctx, session, Scope(org, label=owner), WRITER)
        return Writer(owner, organiser.identity, org)
    username = await username_now(ctx, session)
    if owner.lower() != username.lower():
        log.info("access.refused", user_id=session.user_id, owner=owner, role=WRITER.value)
        raise Forbidden(
            f"This needs the {WRITER.value} role at {owner}. Ask an admin of {owner} if "
            "you need it."
        )
    return Writer(own_label(username), await as_user(ctx, session), username)


async def writer_or_none(ctx: Context, session: Session, owner: str) -> Writer | None:
    try:
        return await writer_at(ctx, session, owner)
    except Forbidden, InvalidName:
        return None


async def as_user(ctx: Context, session: Session) -> AsUser:
    return AsUser(session.user_id, await sessions.credential_for(ctx, session.id))


async def username_now(ctx: Context, session: Session) -> str:
    """The session keeps the one they signed in with, which a rename leaves
    behind, and someone else may since have taken it.
    """
    try:
        return (await users.find(ctx, session.user_id)).username
    except PortError as exc:
        raise making.failure(exc, "workflows.step_failed", user_id=str(session.user_id)) from None


def own_label(username: str) -> str:
    """`InvalidName` when the lower-cased username breaks the name rules, as
    one with a dot does, since a workflow named by it could not be referred to.
    """
    label = username.lower()
    try:
        return validate_name(label)
    except InvalidName:
        raise InvalidName(
            f"Your username {username!r} cannot be used to name a workflow, since it has "
            "characters other than lower case letters, digits, hyphens and underscores. Make "
            "the workflow under an org instead."
        ) from None


async def place_of(ctx: Context, owner: str, name: str) -> WorkflowId:
    validate_name(owner)
    validate_name(name)
    return await names.workflow_place(ctx, owner, name)


def not_readable(owner: str, name: str) -> NotFound:
    return NotFound(f"There is no workflow {owner}/{name} that you can read.")

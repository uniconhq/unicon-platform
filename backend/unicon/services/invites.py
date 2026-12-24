"""Invites to a place in a contest, into a contestant, or to an organiser's
role. An invite is a row of the platform's own, because it may name an address
with no account behind it, which the git host has nothing to hold.

Making, sending again, withdrawing, accepting and declining take the org's
lock on role changes, so two organisers cannot both make the same invite and
an acceptance never passes a grant or a removal. The mail goes out after the
request commits, so a slow or down mail server never fails an organiser's
click; `mail_status` says what became of it.

An invite to an address becomes the person's when they list their invites or
open its link and the git host has confirmed the address is theirs; matching then
rather than at sign-in covers an address confirmed later and costs every
sign-in nothing. With Forgejo an email invite needs `REGISTER_EMAIL_CONFIRM`
on wherever people sign themselves up.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, update

from unicon.db.tables import Contestant as ContestantRow
from unicon.db.tables import Invite as InviteRow
from unicon.domain import contestants as contestant_rules
from unicon.domain import invites as rules
from unicon.domain.contestants import ContestantRef
from unicon.domain.errors import (
    AlreadyInvited,
    ContestantConflict,
    Forbidden,
    InvalidInvite,
    InviteLimit,
    NoInviteWay,
    NotFound,
    PortError,
    Unavailable,
)
from unicon.domain.identity import User
from unicon.domain.ids import ContestId
from unicon.domain.invites import Grant, InviteStatus, MailStatus
from unicon.domain.names import ScopeNames
from unicon.domain.registration import REGISTERED
from unicon.domain.roles import Role, RoleGrant, Scope, ScopeKind, contest_id_of, holds
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.port.mail import Mail
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import contestants, names, roles, users
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view
from unicon.services.turns import Turns

log = get_logger(__name__)

NO_SUCH_INVITE = "There is no such invite."
LISTED_MAX = 500
"""The most invites one scope's list shows, newest first."""
ORG_DAILY_MAX = 1000
"""A course inviting its whole class fits, and an org made to send mail at
strangers runs out."""
SEND_AGAIN_AFTER = timedelta(minutes=10)
"""How long after a mail went out the same invite may be mailed again."""
MAILS_AT_ONCE = 4
_mailing = Turns(MAILS_AT_ONCE)


@dataclass(frozen=True, slots=True)
class Invite:
    """An invite as organisers and the person it is for see it.
    `contest_title` is none at an org or when the contest's settings do not
    read; `expired` is a pending invite past its expiry.
    """

    id: uuid.UUID
    scope: Scope
    where: ScopeNames
    contest_title: str | None
    grants: Grant
    contestant: ContestantRef | None
    username: str | None
    email: str | None
    invited_by: User | None
    status: InviteStatus
    expired: bool
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    mail_status: MailStatus
    mailed_at: datetime | None
    may_change: bool = False


@dataclass(frozen=True, slots=True)
class Accepted:
    """`entered` is the contestant the person is in now, for a place in a contest."""

    invite: Invite
    entered: contestants.Entered | None


@dataclass(frozen=True, slots=True)
class Target:
    """A username is looked up at the git host at once; an address is matched later."""

    user: User | None
    address: str | None


@action
async def create(
    ctx: Context,
    organiser: Organiser,
    scope: Scope,
    grants: Grant,
    *,
    username: str | None = None,
    email: str | None = None,
    lifetime: timedelta | None = None,
    contestant: uuid.UUID | None = None,
) -> Invite:
    """Needs the manager role at the scope, and admin to invite an admin."""
    _require_to_grant(organiser, scope, grants)
    if grants is Grant.MEMBER:
        raise InvalidInvite("Only a member of a team can invite someone into it.")
    if contestant is not None and grants is not Grant.CONTESTANT:
        raise InvalidInvite("An invite into a team can only offer a place in the contest.")
    rules.checked_target(username, email)
    standing = rules.checked_lifetime(lifetime)
    await roles.one_change_at_a_time(ctx, scope.org)
    await roles.require_scope(ctx, scope)
    if grants is Grant.CONTESTANT:
        await _refuse_no_invite_way(ctx, contest_id_of(scope))
    named = await target(ctx, username, email)
    if named.user is not None:
        await _refuse_held(ctx, named.user, scope, grants, contestant)
    if contestant is not None:
        await _refuse_full_contestant(ctx, contest_id_of(scope), contestant)
    made = await make(
        ctx,
        scope,
        grants,
        named,
        invited_by=organiser.user.id,
        contestant=contestant,
        lifetime=standing,
    )
    return _as_read_by(organiser, made)


async def target(ctx: Context, username: str | None, email: str | None) -> Target:
    named, address = rules.checked_target(username, email)
    user = await roles.person_named(ctx, named) if named is not None else None
    return Target(user, address)


async def make(
    ctx: Context,
    scope: Scope,
    grants: Grant,
    named: Target,
    *,
    invited_by: int,
    contestant: uuid.UUID | None = None,
    lifetime: timedelta | None = None,
) -> Invite:
    """The caller has checked who may make it, and a member's invite against
    its contestant's own limit.
    """
    await refuse_twice(ctx, scope, grants, named, contestant)
    if grants is not Grant.MEMBER:
        await _refuse_too_many(ctx, scope.org)
    token = rules.new_token()
    row = InviteRow(
        scope=scope.path,
        grants=grants.value,
        username=named.user.username if named.user is not None else None,
        email=named.address,
        user_id=named.user.id if named.user is not None else None,
        invited_by_user_id=invited_by,
        token_hash=rules.token_hash(token),
        status=InviteStatus.PENDING,
        created_at=ctx.now,
        expires_at=ctx.now + (lifetime or rules.LIFETIME),
        mail_status=MailStatus.WAITING if ctx.adapters.mail.configured else MailStatus.OFF,
        contestant_id=contestant,
    )
    ctx.db.add(row)
    await ctx.db.flush()
    await ctx.db.refresh(row)
    _mail_later(ctx, row, token)
    log.info(
        "invites.created",
        invite=str(row.id),
        scope=scope.path,
        grants=grants.value,
        contestant=str(contestant) if contestant is not None else None,
        by_user_id=invited_by,
        to_user_id=row.user_id,
    )
    return await view(ctx, row)


@action
async def at(ctx: Context, organiser: Organiser, scope: Scope) -> tuple[Invite, ...]:
    """The invites made at the scope, newest first, whatever became of them."""
    require(organiser, scope, Role.OBSERVER)
    rows = (
        await ctx.db.execute(
            select(InviteRow)
            .where(InviteRow.scope == scope.path)
            .order_by(InviteRow.created_at.desc(), InviteRow.id)
            .limit(LISTED_MAX)
        )
    ).scalars()
    return tuple(_as_read_by(organiser, invite) for invite in await _views(ctx, list(rows)))


@action
async def send_again(ctx: Context, organiser: Organiser, scope: Scope, invite: uuid.UUID) -> Invite:
    """Mail a pending invite again, expired or not, with a new token, since
    the old one was never kept, so its link stops working; the invite gets
    its whole lifetime again from now.
    """
    row = await _organisers(ctx, organiser, scope, invite)
    if row.status != InviteStatus.PENDING:
        rules.refuse_closed(row.status, row.expires_at, ctx.now, "sent again")
    if not ctx.adapters.mail.configured:
        raise InvalidInvite(
            "This Unicon sends no email. The person will find the invite in Unicon once they "
            "sign in."
        )
    if row.mailed_at is not None and ctx.now < row.mailed_at + SEND_AGAIN_AFTER:
        retry_at = row.mailed_at + SEND_AGAIN_AFTER
        raise InviteLimit(
            f"This invite was emailed a few minutes ago. Send it again after {retry_at:%H:%M} UTC.",
            retry_at=retry_at.isoformat(),
        )
    token = rules.new_token()
    row.expires_at = ctx.now + (row.expires_at - row.created_at)
    row.created_at = ctx.now
    row.token_hash = rules.token_hash(token)
    row.mail_status = MailStatus.WAITING
    row.mailed_at = None
    await ctx.db.flush()
    _mail_later(ctx, row, token)
    log.info("invites.sent_again", invite=str(row.id), by_user_id=organiser.user.id)
    return _as_read_by(organiser, await view(ctx, row))


@action
async def withdraw(ctx: Context, organiser: Organiser, scope: Scope, invite: uuid.UUID) -> Invite:
    """An accepted invite to a place in a contest can be withdrawn too,
    since it lets its person in by the invite way when they register again.
    """
    row = await _organisers(ctx, organiser, scope, invite)
    accepted_place = row.status == InviteStatus.ACCEPTED and row.grants == Grant.CONTESTANT
    if row.status != InviteStatus.PENDING and not accepted_place:
        rules.refuse_closed(row.status, row.expires_at, ctx.now, "withdrawn")
    row.status = InviteStatus.WITHDRAWN
    row.decided_at = ctx.now
    await ctx.db.flush()
    log.info("invites.withdrawn", invite=str(row.id), by_user_id=organiser.user.id)
    return _as_read_by(organiser, await view(ctx, row))


@action
async def mine(ctx: Context, session: Session) -> tuple[Invite, ...]:
    """The signed-in person's pending invites that have not expired, newest first."""
    await _attach(ctx, session.user_id)
    rows = (
        await ctx.db.execute(
            select(InviteRow)
            .where(
                InviteRow.user_id == session.user_id,
                InviteRow.status == InviteStatus.PENDING,
                InviteRow.expires_at > ctx.now,
            )
            .order_by(InviteRow.created_at.desc(), InviteRow.id)
        )
    ).scalars()
    return await _views(ctx, list(rows))


@action
async def by_token(ctx: Context, session: Session, token: str) -> Invite:
    """`NotFound` for an invite that is not the signed-in person's."""
    row = (
        await ctx.db.execute(
            select(InviteRow).where(InviteRow.token_hash == rules.token_hash(token))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound(NO_SUCH_INVITE)
    if row.user_id is None and row.status == InviteStatus.PENDING:
        if not await _attach(ctx, session.user_id):
            raise Unavailable("The server did not answer. Try the link again in a moment.")
        await ctx.db.refresh(row)
    if row.user_id != session.user_id:
        raise NotFound(NO_SUCH_INVITE)
    return await view(ctx, row)


@action
async def accept(
    ctx: Context, session: Session, invite: uuid.UUID, *, code: str | None = None
) -> Accepted:
    """Grants what the invite carries, as long as whoever sent it may still
    grant it. An organiser role never lowers a role the person holds.
    """
    row = await _persons(ctx, session, invite, "accepted")
    grants = Grant(row.grants)
    role = grants.role
    entered: contestants.Entered | None = None
    if role is not None:
        user = User(id=session.user_id, username=session.username)
        await roles.grant_invited(
            ctx, row.invited_by_user_id, scope_of(row.scope), user, role, invite=str(row.id)
        )
    else:
        if grants is Grant.CONTESTANT:
            await roles.refuse_unless_may_grant(
                ctx, row.invited_by_user_id, scope_of(row.scope), Role.MANAGER
            )
        entered = await contestants.take_place(ctx, session, row, code=code)
    row.status = InviteStatus.ACCEPTED
    row.decided_at = ctx.now
    await ctx.db.flush()
    log.info("invites.accepted", invite=str(row.id), user_id=session.user_id)
    return Accepted(await view(ctx, row), entered)


@action
async def decline(ctx: Context, session: Session, invite: uuid.UUID) -> Invite:
    """`NotFound` for an invite that is not the signed-in person's."""
    row = await _persons(ctx, session, invite, "declined")
    row.status = InviteStatus.DECLINED
    row.decided_at = ctx.now
    await ctx.db.flush()
    log.info("invites.declined", invite=str(row.id), user_id=session.user_id)
    return await view(ctx, row)


async def accepted_place(ctx: Context, contest: str, user_id: int) -> bool:
    """Such an invite lets them in by the invite way, and shows them a hidden
    contest while they are in no contestant there.
    """
    found = await ctx.db.scalar(
        select(InviteRow.id)
        .where(
            InviteRow.user_id == user_id,
            InviteRow.status == InviteStatus.ACCEPTED,
            InviteRow.grants == Grant.CONTESTANT,
            InviteRow.scope == contest,
        )
        .limit(1)
    )
    return found is not None


async def accepted_places(ctx: Context, user_id: int) -> frozenset[str]:
    found = await ctx.db.execute(
        select(InviteRow.scope).where(
            InviteRow.user_id == user_id,
            InviteRow.status == InviteStatus.ACCEPTED,
            InviteRow.grants == Grant.CONTESTANT,
        )
    )
    return frozenset(found.scalars())


def may_invite(grants: Iterable[RoleGrant], scope: Scope, offered: Grant) -> bool:
    """A manager may, and only an admin for an admin."""
    return roles.may_change(grants, scope, offered.role or Role.MANAGER)


def _as_read_by(organiser: Organiser, invite: Invite) -> Invite:
    return replace(invite, may_change=may_invite(organiser.grants, invite.scope, invite.grants))


def _require_to_grant(organiser: Organiser, scope: Scope, grants: Grant) -> None:
    require(organiser, scope, Role.MANAGER)
    if not may_invite(organiser.grants, scope, grants):
        raise Forbidden(f"Only an admin of {scope.name} can invite another admin there.")
    if grants.role is None and scope.kind is not ScopeKind.CONTEST:
        raise InvalidInvite("An invite to enter a contest is made from that contest.")


async def _refuse_no_invite_way(ctx: Context, contest: ContestId) -> None:
    settings = await contestant_view.contest(ctx, contest)
    if settings.registration.invite_way is None:
        raise NoInviteWay(
            "This contest has no way in by invite, so nobody invited could enter it. Add a way "
            "in by invite first."
        )


async def _refuse_held(
    ctx: Context, user: User, scope: Scope, grants: Grant, contestant: uuid.UUID | None
) -> None:
    """Refuse inviting someone to what they hold already, or could not take."""
    role = grants.role
    if role is not None:
        if holds(await ctx.adapters.orgs.roles_of_user(user.id), scope, role):
            raise InvalidInvite(f"{user.username} already has that role at {scope.name}.")
        try:
            await roles.refuse_if_contestant(ctx, user, scope)
        except ContestantConflict as exc:
            raise InvalidInvite(exc.detail) from None
        return
    contest = contest_id_of(scope)
    found = await contestants.of_person(ctx, contest, user.id)
    if found is not None and contestant is not None and found.id == contestant:
        raise InvalidInvite(f"{user.username} is in that team already.")
    if found is not None and contestant is None and found.status in REGISTERED:
        raise InvalidInvite(f"{user.username} has already entered this contest.")
    if await roles.holds_role_in_contest(ctx, user.id, contest):
        raise InvalidInvite(f"{user.username} has a role at this contest, so they cannot enter it.")


async def _refuse_full_contestant(ctx: Context, contest: ContestId, contestant: uuid.UUID) -> None:
    """Its members and the invites waiting to join it are counted with its
    row held.
    """
    settings = await contestant_view.contest(ctx, contest)
    row = (
        await ctx.db.execute(
            select(ContestantRow)
            .where(ContestantRow.id == contestant, ContestantRow.contest_id == contest)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound(contestants.NO_SUCH_CONTESTANT)
    waiting = await ctx.db.scalar(
        select(func.count())
        .select_from(InviteRow)
        .where(
            InviteRow.contestant_id == contestant,
            InviteRow.status == InviteStatus.PENDING,
            InviteRow.expires_at > ctx.now,
        )
    )
    contestant_rules.refuse_full(
        len(await contestants.member_ids(ctx, contestant)) + (waiting or 0),
        settings.contestants.most,
    )


async def refuse_twice(
    ctx: Context, scope: Scope, grants: Grant, named: Target, contestant: uuid.UUID | None
) -> None:
    """Refused, since the invite waiting already can be sent again instead."""
    target = (
        InviteRow.user_id == named.user.id
        if named.user is not None
        else InviteRow.email == named.address
    )
    found = await ctx.db.scalar(
        select(InviteRow.id)
        .where(
            InviteRow.scope == scope.path,
            InviteRow.grants == grants,
            InviteRow.contestant_id.is_not_distinct_from(contestant),
            InviteRow.status == InviteStatus.PENDING,
            InviteRow.expires_at > ctx.now,
            target,
        )
        .limit(1)
    )
    if found is not None:
        raise AlreadyInvited(
            "That person already has this invite. Send it again instead.", invite=str(found)
        )


async def _refuse_too_many(ctx: Context, org: str) -> None:
    """Members' invites into their contestants count under their own limit, so
    no contestant can spend the org's.
    """
    since = ctx.now - timedelta(days=1)
    made = await ctx.db.scalar(
        select(func.count())
        .select_from(InviteRow)
        .where(
            or_(InviteRow.scope == org, InviteRow.scope.startswith(f"{org}/", autoescape=True)),
            InviteRow.grants != Grant.MEMBER,
            InviteRow.created_at > since,
        )
    )
    if (made or 0) >= ORG_DAILY_MAX:
        retry_at = ctx.now + timedelta(hours=1)
        raise InviteLimit(
            f"This org has made {ORG_DAILY_MAX} invites in the last day, the most it can. Make "
            "more later.",
            retry_at=retry_at.isoformat(),
        )


async def _organisers(
    ctx: Context, organiser: Organiser, scope: Scope, invite: uuid.UUID
) -> InviteRow:
    """Held until the unit of work ends. `NotFound` for one made elsewhere."""
    require(organiser, scope, Role.MANAGER)
    await roles.one_change_at_a_time(ctx, scope.org)
    row = (
        await ctx.db.execute(
            select(InviteRow)
            .where(InviteRow.id == invite, InviteRow.scope == scope.path)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound(NO_SUCH_INVITE)
    _require_to_grant(organiser, scope, Grant(row.grants))
    return row


async def _persons(ctx: Context, session: Session, invite: uuid.UUID, doing: str) -> InviteRow:
    """Held until the unit of work ends."""
    found = await ctx.db.scalar(select(InviteRow.scope).where(InviteRow.id == invite))
    if found is not None:
        await roles.one_change_at_a_time(ctx, scope_of(found).org)
    row = (
        await ctx.db.execute(
            select(InviteRow)
            .where(InviteRow.id == invite, InviteRow.user_id == session.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound(NO_SUCH_INVITE)
    rules.refuse_closed(row.status, row.expires_at, ctx.now, doing)
    return row


async def _attach(ctx: Context, user_id: int) -> bool:
    """False when the git host did not answer, which attaches nothing this
    time; the next look tries again.
    """
    try:
        emails = await ctx.adapters.identity.verified_emails(user_id)
    except PortError as exc:
        log.warning("invites.emails_unread", user_id=user_id, error=type(exc).__name__)
        return False
    addresses = sorted({email.strip().lower() for email in emails if email.strip()})
    if not addresses:
        return True
    attached = await ctx.db.execute(
        update(InviteRow)
        .where(
            InviteRow.user_id.is_(None),
            InviteRow.status == InviteStatus.PENDING,
            or_(*(InviteRow.email == address for address in addresses)),
        )
        .values(user_id=user_id)
        .returning(InviteRow.id)
    )
    for invite in attached.scalars():
        log.info("invites.matched", invite=str(invite), user_id=user_id)
    return True


async def forget_person(ctx: Context, user_id: int) -> None:
    """Withdraw every pending invite to someone whose account is going."""
    await ctx.db.execute(
        update(InviteRow)
        .where(InviteRow.user_id == user_id, InviteRow.status == InviteStatus.PENDING)
        .values(status=InviteStatus.WITHDRAWN, decided_at=ctx.now)
    )


@action
async def fail_waiting(ctx: Context) -> None:
    """Called as the backend starts, when no process is mailing: the token of
    a mail the last one never sent is gone, so only sending again helps.
    """
    await ctx.db.execute(
        update(InviteRow)
        .where(InviteRow.mail_status == MailStatus.WAITING)
        .values(mail_status=MailStatus.FAILED)
    )


def _mail_later(ctx: Context, row: InviteRow, token: str) -> None:
    if row.mail_status != MailStatus.WAITING:
        return
    invite, hashed = row.id, row.token_hash

    async def work(later: Context) -> None:
        await _send(later, invite, hashed, token)

    ctx.in_background(work)


async def _send(ctx: Context, invite: uuid.UUID, hashed: bytes, token: str) -> None:
    """The connection is let go of before the git host or the mail server is
    asked anything; a mail that cannot be built or sent, for whatever reason,
    is `failed` and never left `waiting`.
    """
    async with _mailing():
        row = await ctx.db.get(InviteRow, invite)
        if (
            row is None
            or row.token_hash != hashed
            or row.status != InviteStatus.PENDING
            or row.mail_status != MailStatus.WAITING
        ):
            return
        contestant = (
            await ctx.db.get(ContestantRow, row.contestant_id) if row.contestant_id else None
        )
        draft = _Draft(
            invite=row.id,
            scope=scope_of(row.scope),
            grants=Grant(row.grants),
            email=row.email,
            user_id=row.user_id,
            invited_by=row.invited_by_user_id,
            expires_at=row.expires_at,
            contestant=contestant,
        )
        await ctx.db.commit()
        status = MailStatus.FAILED
        try:
            mail = await _mail(ctx, draft, token)
            await ctx.db.commit()
            if mail is not None:
                await ctx.adapters.mail.send(mail)
                status = MailStatus.SENT
        except Exception as exc:  # noqa: BLE001 - a traceback could hold the invitee's address
            log.warning("invites.mail_failed", invite=str(invite), error=type(exc).__name__)
            await ctx.db.rollback()
        await ctx.db.execute(
            update(InviteRow)
            .where(InviteRow.id == invite, InviteRow.token_hash == hashed)
            .values(mail_status=status, mailed_at=ctx.now if status is MailStatus.SENT else None)
        )
        log.info("invites.mailed", invite=str(invite), status=status.value)


@dataclass(frozen=True, slots=True)
class _Draft:
    """What an invite's mail is written from, read before the git host is asked."""

    invite: uuid.UUID
    scope: Scope
    grants: Grant
    email: str | None
    user_id: int | None
    invited_by: int
    expires_at: datetime
    contestant: ContestantRow | None


async def _mail(ctx: Context, draft: _Draft, token: str) -> Mail | None:
    """None for a username whose account has no confirmed address."""
    address = draft.email
    if address is None:
        assert draft.user_id is not None
        emails = await ctx.adapters.identity.verified_emails(draft.user_id)
        if not emails:
            log.info("invites.no_address", invite=str(draft.invite))
            return None
        address = emails[0]
    where = await _where_in_words(ctx, draft.scope)
    inviter = await users.find_or_none(ctx, draft.invited_by)
    by = inviter.username if inviter is not None else "An organiser"
    into = (
        (await contestants.ref(ctx, draft.contestant)).name
        if draft.contestant is not None
        else None
    )
    what = _offer(draft.grants, where, into)
    link = f"{str(ctx.settings.public_url).rstrip('/')}/invites#{token}"
    text = (
        f"{by} has invited you to {what} on Unicon.\n\n"
        f"Open this link to accept or decline it:\n{link}\n\n"
        f"Sign in first, or make an account with this address if you have none; "
        f"the invite waits for you in Unicon either way.\n"
        f"It expires on {draft.expires_at:%d %B %Y at %H:%M} UTC.\n"
    )
    return Mail(to=address, subject=f"You are invited to {what}", text=text)


def _offer(grants: Grant, where: str, into: str | None) -> str:
    if into is not None:
        return f"join {into} in {where}"
    if grants is Grant.CONTESTANT:
        return f"take part in {where}"
    article = "an" if grants is Grant.ADMIN or grants is Grant.OBSERVER else "a"
    return f"be {article} {grants.value} of {where}"


def _contest_of(scope: Scope) -> ContestId | None:
    return contest_id_of(scope) if scope.contest is not None else None


async def _contest_title(ctx: Context, contest: ContestId) -> str | None:
    """None when the settings do not read or the git host did not answer: a
    title shown is never worth a refusal.
    """
    try:
        return (await contestant_view.contest(ctx, contest)).name
    except PortError:
        return None


async def _where_in_words(ctx: Context, scope: Scope) -> str:
    names_of = await names.scope_names(ctx, scope)
    contest = _contest_of(scope)
    title = await _contest_title(ctx, contest) if contest is not None else None
    if title is None:
        return names_of.path
    return f"{names_of.task} in {title}" if names_of.task is not None else title


def scope_of(path: str) -> Scope:
    return Scope(*path.split("/"))


async def view(ctx: Context, row: InviteRow) -> Invite:
    return (await _views(ctx, [row]))[0]


async def _views(ctx: Context, rows: list[InviteRow]) -> tuple[Invite, ...]:
    scopes = {row.scope: scope_of(row.scope) for row in rows}
    named = await names.scopes_named(ctx, scopes.values())
    wanted = sorted({row.contestant_id for row in rows if row.contestant_id is not None})
    into = (
        (await ctx.db.scalars(select(ContestantRow).where(ContestantRow.id.in_(wanted)))).all()
        if wanted
        else []
    )
    shown = await contestants.display_names(ctx, into)
    titles: dict[ContestId, str | None] = {}
    for scope in scopes.values():
        contest = _contest_of(scope)
        if contest is not None and contest not in titles:
            titles[contest] = await _contest_title(ctx, contest)
    inviters: dict[int, User | None] = {}
    for row in rows:
        if row.invited_by_user_id not in inviters:
            inviters[row.invited_by_user_id] = await users.find_or_none(ctx, row.invited_by_user_id)
    return tuple(
        Invite(
            id=row.id,
            scope=scopes[row.scope],
            where=named.get(scopes[row.scope]) or ScopeNames(org=scopes[row.scope].org),
            contest_title=titles.get(_contest_of(scopes[row.scope]) or ContestId("")),
            grants=Grant(row.grants),
            contestant=(
                ContestantRef(row.contestant_id, shown[row.contestant_id])
                if row.contestant_id is not None and row.contestant_id in shown
                else None
            ),
            username=row.username,
            email=row.email,
            invited_by=inviters[row.invited_by_user_id],
            status=row.status,
            expired=row.status == InviteStatus.PENDING and ctx.now >= row.expires_at,
            created_at=row.created_at,
            expires_at=row.expires_at,
            decided_at=row.decided_at,
            mail_status=row.mail_status,
            mailed_at=row.mailed_at,
        )
        for row in rows
    )

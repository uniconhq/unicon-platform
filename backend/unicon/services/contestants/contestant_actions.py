import uuid

from sqlalchemy import select

from unicon.db.tables import Invite as InviteRow
from unicon.domain import registration
from unicon.domain.errors import AlreadyRegistered, InContestant, IsOrganiser, NotFound, refuse
from unicon.domain.ids import ContestId
from unicon.domain.invites import Grant, InviteStatus
from unicon.domain.roles import contest_scope
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import invites, roles, users
from unicon.services.contestants import guards
from unicon.services.contestants.contestant_rows import (
    _after_join,
    _make,
    _new_name,
    _rename,
    _take_out,
)
from unicon.services.contestants.guards import (
    _emails,
    _held_own,
    _hold_contestants,
    _hold_invites_into,
    _hold_places,
    _own,
    _refuse_fixed,
    _refuse_full,
    _refuse_organiser,
    _refuse_window,
    _sent_today,
    _waiting,
)
from unicon.services.contestants.queries import membership, submitted
from unicon.services.contestants.records import NO_TEAM_TO_INVITE, NOT_IN_ONE, Contestant, Mine
from unicon.services.contestants.refusals import (
    alone_refusal,
    invite_refusal,
    leave_refusal,
    rename_refusal,
    room_refusal,
)
from unicon.services.contestants.views import own_view, panel
from unicon.services.member_lookup import member_ids
from unicon.services.release import SeenContest

log = get_logger(__name__)


@action
async def register(
    ctx: Context,
    seen: SeenContest,
    *,
    name: str | None = None,
    code: str | None = None,
) -> Contestant:
    """Each rule's own refusal."""
    contest, settings = seen.contest, seen.settings
    _refuse_window(settings, ctx.now)
    _refuse_fixed(settings, ctx.now)
    user = await users.find(ctx, seen.session.user_id)
    emails = await _emails(ctx, user.id, settings)
    await roles.one_change_at_a_time(ctx, contest_scope(contest).org)
    await _refuse_organiser(ctx, user.id, contest)
    await guards._hold_people(ctx, contest, [user.id])
    if await membership(ctx, contest, user.id) is not None:
        raise AlreadyRegistered("You have already entered this contest.")
    qualified = registration.qualify(
        settings.registration, emails=emails, code=code, invited=seen.person.invited
    )
    await _hold_places(ctx, contest)
    await _refuse_full(ctx, contest, settings)
    named = _new_name(settings, name)
    row = await _make(ctx, contest, named, user.id, qualified, by=user.id)
    log.info("contestants.registered", contestant=str(row.id), contest=contest, user_id=user.id)
    await _after_join(ctx, row, settings, qualified.approval)
    return await own_view(ctx, seen, row)


@action
async def mine(ctx: Context, session: Session, contest: ContestId) -> Mine:
    """`NotFound` for a contest they neither see nor are in."""
    settings, person = await _own(ctx, session, contest)
    return await panel(ctx, session, contest, settings, person)


@action
async def invite(
    ctx: Context,
    session: Session,
    contest: ContestId,
    *,
    username: str | None = None,
    email: str | None = None,
) -> invites.Invite:
    """Mail the person invited once it commits."""
    settings, _ = await _own(ctx, session, contest)
    refuse(alone_refusal(settings, NO_TEAM_TO_INVITE))
    target = await invites.target(ctx, username, email)
    await roles.one_change_at_a_time(ctx, contest_scope(contest).org)
    row = await _held_own(ctx, contest, session.user_id)
    refuse(invite_refusal(settings, ctx.now, row.status, submitted=await submitted(ctx, row)))
    if target.user is not None:
        if target.user.id in await member_ids(ctx, row.id):
            raise InContestant(f"{target.user.username} is in this team already.")
        if await roles.holds_role_in_contest(ctx, target.user.id, contest):
            raise IsOrganiser(
                f"{target.user.username} has a role at this contest, so they cannot enter it."
            )
    await invites.refuse_twice(ctx, contest_scope(contest), Grant.MEMBER, target, row.id)
    refuse(
        room_refusal(
            settings,
            ctx.now,
            taken=len(await member_ids(ctx, row.id)) + await _waiting(ctx, row.id),
            sent=await _sent_today(ctx, row.id),
        )
    )
    made = await invites.make(
        ctx,
        contest_scope(contest),
        Grant.MEMBER,
        target,
        invited_by=session.user_id,
        contestant=row.id,
    )
    log.info("contestants.invited", contestant=str(row.id), invite=str(made.id), by=session.user_id)
    return made


@action
async def withdraw_invite(
    ctx: Context, session: Session, contest: ContestId, invite: uuid.UUID
) -> invites.Invite:
    """`NotFound` for any invite but a member's still waiting."""
    await _own(ctx, session, contest)
    found = (
        await ctx.db.execute(
            select(InviteRow)
            .where(
                InviteRow.id == invite,
                InviteRow.scope == contest,
                InviteRow.grants == Grant.MEMBER,
                InviteRow.status == InviteStatus.PENDING,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if found is None or found.contestant_id is None:
        raise NotFound(invites.NO_SUCH_INVITE)
    await _hold_contestants(ctx, contest, [found.contestant_id])
    if session.user_id not in await member_ids(ctx, found.contestant_id):
        raise NotFound(invites.NO_SUCH_INVITE)
    found.status = InviteStatus.WITHDRAWN
    found.decided_at = ctx.now
    await ctx.db.flush()
    log.info("contestants.invite_withdrawn", invite=str(invite), by=session.user_id)
    return await invites.view(ctx, found)


@action
async def leave(ctx: Context, session: Session, contest: ContestId) -> None:
    """Their access to its workspace goes; what it made stays the
    contestant's."""
    settings, _ = await _own(ctx, session, contest)
    await guards._hold_people(ctx, contest, [session.user_id])
    member = await membership(ctx, contest, session.user_id)
    if member is None:
        raise NotFound(NOT_IN_ONE)
    await _hold_invites_into(ctx, [member.contestant_id])
    (row,) = await _hold_contestants(ctx, contest, [member.contestant_id])
    refuse(leave_refusal(settings, ctx.now, row.status, submitted=await submitted(ctx, row)))
    await _take_out(ctx, row, member, settings)
    log.info("contestants.left", contestant=str(row.id), user_id=session.user_id)


@action
async def rename(ctx: Context, session: Session, contest: ContestId, name: str) -> Contestant:
    """Before its roster locks."""
    settings, person = await _own(ctx, session, contest)
    checked = _new_name(settings, name)
    row = await _held_own(ctx, contest, session.user_id)
    refuse(rename_refusal(settings, ctx.now, row.status, submitted=await submitted(ctx, row)))
    await _rename(ctx, row, checked)
    log.info("contestants.renamed", contestant=str(row.id), by=session.user_id)
    return await own_view(ctx, SeenContest(session, contest, settings, person), row)

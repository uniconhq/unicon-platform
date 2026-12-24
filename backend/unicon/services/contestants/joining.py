from sqlalchemy import select

from unicon.db.tables import Contestant as ContestantRow
from unicon.db.tables import ContestantMember
from unicon.db.tables import Invite as InviteRow
from unicon.domain import contestants as rules
from unicon.domain import registration
from unicon.domain.contestants import MemberStatus
from unicon.domain.definitions import ContestDefinition
from unicon.domain.errors import InContestant, InviteRequired, NotFound, refuse
from unicon.domain.identity import User
from unicon.domain.ids import ContestId
from unicon.domain.invites import Grant
from unicon.domain.registration import ORGANISER, Qualified, WayKind
from unicon.domain.roles import contest_id_of
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import invites, users
from unicon.services.contestants import guards
from unicon.services.contestants.contestant_rows import (
    _after_join,
    _free_name,
    _join,
    _make,
    _take_out,
    _withdraw,
)
from unicon.services.contestants.guards import (
    _emails,
    _hold_contestants,
    _hold_invites_into,
    _hold_places,
    _refuse_full,
    _refuse_organiser,
    _refuse_shut,
    _refuse_window,
)
from unicon.services.contestants.queries import membership, ref, submitted
from unicon.services.contestants.records import Entered
from unicon.services.contestants.refusals import move_refusal
from unicon.services.member_lookup import member_ids
from unicon.services.publications import contestant_view

log = get_logger(__name__)


async def take_place(
    ctx: Context, session: Session, invite: InviteRow, *, code: str | None
) -> Entered:
    """An organiser's place in the contest or a member's in a contestant. The
    caller holds the org's lock on role changes and the invite.
    """
    contest = contest_id_of(invites.scope_of(invite.scope))
    settings = await contestant_view.contest(ctx, contest)
    _refuse_shut(settings, ctx.now)
    by_organiser = invite.grants == Grant.CONTESTANT
    user = await users.find(ctx, session.user_id)
    if invite.contestant_id is None:
        return await _register_invited(ctx, contest, settings, user)
    invited = by_organiser or await invites.accepted_place(ctx, contest, user.id)
    emails = () if by_organiser else await _emails(ctx, user.id, settings)
    await _refuse_organiser(ctx, user.id, contest)
    await guards._hold_people(ctx, contest, [user.id])
    current = await membership(ctx, contest, user.id)
    if current is not None and current.contestant_id == invite.contestant_id:
        raise InContestant("You are in this team already.")
    wanted = [invite.contestant_id, *([current.contestant_id] if current is not None else [])]
    if current is not None:
        await _hold_invites_into(ctx, [current.contestant_id])
    held = {row.id: row for row in await _hold_contestants(ctx, contest, wanted)}
    target = held[invite.contestant_id]
    registration.refuse_undecidable(target.status, registration.REGISTERED, "joined")
    if not by_organiser:
        _refuse_window(settings, ctx.now)
        rules.refuse_locked(settings, ctx.now, submitted=await submitted(ctx, target))
    rules.refuse_full(len(await member_ids(ctx, target.id)), settings.contestants.most)
    if by_organiser:
        qualified = ORGANISER
    else:
        qualified = registration.qualify(
            settings.registration, emails=emails, code=code, invited=invited
        )
    if current is not None:
        source = held[current.contestant_id]
        await _refuse_moving(ctx, settings, source)
        await _take_out(ctx, source, current, settings)
    await _join(ctx, target, settings, user.id, qualified)
    log.info(
        "contestants.joined", contestant=str(target.id), user_id=user.id, invite=str(invite.id)
    )
    return Entered(await ref(ctx, target), target.status, "joined")


async def _register_invited(
    ctx: Context, contest: ContestId, settings: ContestDefinition, user: User
) -> Entered:
    """Or find them in the contestant they are in already."""
    await guards._hold_people(ctx, contest, [user.id])
    current = await membership(ctx, contest, user.id)
    if current is not None:
        row = await ctx.db.get(ContestantRow, current.contestant_id)
        assert row is not None
        return Entered(await ref(ctx, row), row.status, "already")
    qualified = _by_invite_way(settings)
    await _refuse_organiser(ctx, user.id, contest)
    await _hold_places(ctx, contest)
    await _refuse_full(ctx, contest, settings)
    name = await _free_name(ctx, contest, user.username) if settings.contestants.most > 1 else None
    row = await _make(ctx, contest, name, user.id, qualified, by=user.id)
    log.info("contestants.registered", contestant=str(row.id), contest=contest, user_id=user.id)
    await _after_join(ctx, row, settings, qualified.approval)
    return Entered(await ref(ctx, row), row.status, "made")


def _by_invite_way(settings: ContestDefinition) -> Qualified:
    """`InviteRequired` once the contest has no invite way."""
    index = settings.registration.invite_way
    if index is None:
        raise InviteRequired(
            "This contest no longer takes people by invite. Ask the organisers how to enter."
        )
    way = settings.registration.ways[index]
    return Qualified(index, WayKind.INVITE, None, way.approval, {"invited": True})


async def _refuse_moving(ctx: Context, settings: ContestDefinition, source: ContestantRow) -> None:
    refuse(move_refusal(settings, ctx.now, source.status, submitted=await submitted(ctx, source)))


async def forget_person(ctx: Context, user_id: int) -> None:
    """For someone whose account is going: withdraw their pending invites,
    and take them out of every contestant whose roster is still open, as
    leaving would. Where the roster has locked they stay, shown as
    `DELETED_USER`: the team was fixed with them in it.
    """
    await _withdraw(ctx, InviteRow.invited_by_user_id == user_id, InviteRow.grants == Grant.MEMBER)
    held = (
        await ctx.db.scalars(
            select(ContestantMember).where(
                ContestantMember.user_id == user_id, ContestantMember.status == MemberStatus.MEMBER
            )
        )
    ).all()
    for found in held:
        contest = found.contest_id
        try:
            settings = await contestant_view.contest(ctx, contest)
        except NotFound:
            continue
        await guards._hold_people(ctx, contest, [user_id])
        await _hold_invites_into(ctx, [found.contestant_id])
        (row,) = await _hold_contestants(ctx, contest, [found.contestant_id])
        member = await membership(ctx, contest, user_id)
        if member is None or rules.locked(settings, ctx.now, submitted=await submitted(ctx, row)):
            continue
        await _take_out(ctx, row, member, settings)
        log.info("contestants.account_left", contestant=str(row.id), user_id=user_id)

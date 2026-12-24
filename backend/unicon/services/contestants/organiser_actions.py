import uuid
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import select

from unicon.db.tables import Contestant as ContestantRow
from unicon.domain import contestants as rules
from unicon.domain import registration
from unicon.domain.errors import ContestantChanged, ContestantHasSubmissions, IsOrganiser, NotFound
from unicon.domain.ids import ContestId
from unicon.domain.registration import ORGANISER, Status
from unicon.domain.roles import Role, contest_scope
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import roles
from unicon.services.access import Organiser, require
from unicon.services.contestants import contestant_rows, guards
from unicon.services.contestants.contestant_rows import (
    _approve,
    _decide,
    _end,
    _join,
    _new_name,
    _rename,
    _take_out,
)
from unicon.services.contestants.guards import (
    _decided,
    _hold_contestants,
    _hold_invites_into,
    _hold_places,
    _managed,
    _refuse_full,
)
from unicon.services.contestants.queries import membership, submitted, workspace_of
from unicon.services.contestants.records import Contestant
from unicon.services.contestants.views import _view, _views
from unicon.services.member_lookup import member_ids
from unicon.services.publications import contestant_view, timelines

log = get_logger(__name__)


@action
async def list_contestants(
    ctx: Context, organiser: Organiser, contest: ContestId
) -> tuple[Contestant, ...]:
    """The earliest registered first. Needs the observer role at the contest."""
    require(organiser, contest_scope(contest), Role.OBSERVER)
    settings = await contestant_view.contest(ctx, contest)
    rows = (
        await ctx.db.scalars(
            select(ContestantRow)
            .where(ContestantRow.contest_id == contest)
            .order_by(ContestantRow.registered_at, ContestantRow.id)
        )
    ).all()
    return await _views(ctx, rows, settings)


@action
async def approve(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    contestant: uuid.UUID,
    *,
    confirm: bool = False,
) -> Contestant:
    """Needs the manager role at the contest. Its extension counts from
    then on, so `ConfirmationRequired` asks before it lets the contestant
    submit after hidden results were shown.
    """
    settings, row = await _decided(
        ctx, organiser, contest, contestant, (Status.PENDING,), "approved"
    )
    rules.refuse_incomplete(settings, len(await member_ids(ctx, row.id)))
    await contestant_rows.refuse_unrevealing(ctx, row, settings, confirm=confirm)
    await _approve(ctx, row, decided_by=organiser.user.id)
    return await _view(ctx, row, settings)


@action
async def reject(
    ctx: Context, organiser: Organiser, contest: ContestId, contestant: uuid.UUID, reason: str
) -> Contestant:
    """Its members can no longer write its workspace, which one approved
    before may have. Needs the manager role at the contest.
    """
    settings, row = await _decided(
        ctx, organiser, contest, contestant, (Status.PENDING,), "rejected"
    )
    checked = registration.checked_reason(reason)
    _decide(ctx, row, Status.REJECTED, decided_by=organiser.user.id, reason=checked)
    await ctx.db.flush()
    await contestant_rows._close_to_all(ctx, row)
    log.info("contestants.rejected", contestant=str(contestant), by=organiser.user.id)
    return await _view(ctx, row, settings)


@action
async def reopen(
    ctx: Context, organiser: Organiser, contest: ContestId, contestant: uuid.UUID
) -> Contestant:
    """Take a rejection back. It takes a place again, so it is refused like
    a new registration, under the same locks. Needs the manager role at the
    contest.
    """
    require(organiser, contest_scope(contest), Role.MANAGER)
    await roles.one_change_at_a_time(ctx, contest_scope(contest).org)
    for user_id in await member_ids(ctx, contestant):
        if await roles.holds_role_in_contest(ctx, user_id, contest):
            raise IsOrganiser(
                "A member of this contestant now has a role at this contest, so the contestant "
                "cannot be reopened."
            )
    await _hold_places(ctx, contest)
    settings, row = await _decided(
        ctx, organiser, contest, contestant, (Status.REJECTED,), "reopened"
    )
    await _refuse_full(ctx, contest, settings)
    row.status = Status.PENDING
    row.decided_at = None
    row.decided_by_user_id = None
    row.reason = None
    await ctx.db.flush()
    await ctx.adapters.workspaces.share_workspace(
        workspace_of(ctx, row), await member_ids(ctx, row.id)
    )
    log.info("contestants.reopened", contestant=str(contestant), by=organiser.user.id)
    return await _view(ctx, row, settings)


@action
async def remove(
    ctx: Context, organiser: Organiser, contest: ContestId, contestant: uuid.UUID
) -> Contestant:
    """What is in its workspace stays. Needs the manager role at the contest."""
    settings, row = await _decided(
        ctx, organiser, contest, contestant, (Status.APPROVED,), "removed"
    )
    _decide(ctx, row, Status.REMOVED, decided_by=organiser.user.id, reason=None)
    await ctx.db.flush()
    await contestant_rows._close_to_all(ctx, row)
    log.info("contestants.removed", contestant=str(contestant), by=organiser.user.id)
    return await _view(ctx, row, settings)


@action
async def extend(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    contestant: uuid.UUID,
    extension: timedelta,
    tasks: Sequence[str] | None = None,
    *,
    confirm: bool = False,
) -> Contestant:
    """Replaces any extension it had, so an extension of nothing takes it
    away; no `tasks` means every task. Needs the manager role at the contest.
    `ConfirmationRequired` asks before allowing submissions after hidden
    results were shown.
    """
    settings, row = await _decided(
        ctx, organiser, contest, contestant, registration.REGISTERED, "given time"
    )
    checked = registration.checked_extension(extension)
    named = registration.checked_tasks(tasks, [entry.id for entry in settings.tasks])
    await timelines.refuse_extension(
        ctx,
        contest,
        settings,
        workspace_of(ctx, row),
        timelines.of_contestant(row),
        timelines.extension_of(int(checked.total_seconds()), named),
        confirm=confirm,
    )
    row.time_extension_seconds = int(checked.total_seconds())
    row.extension_tasks = [*named] if named is not None else None
    await ctx.db.flush()
    log.info(
        "contestants.extended",
        contestant=str(contestant),
        seconds=row.time_extension_seconds,
        by=organiser.user.id,
    )
    return await _view(ctx, row, settings)


@action
async def organise_rename(
    ctx: Context, organiser: Organiser, contest: ContestId, contestant: uuid.UUID, name: str
) -> Contestant:
    """Needs the manager role at the contest."""
    settings = await _managed(ctx, organiser, contest)
    checked = _new_name(settings, name)
    (row,) = await _hold_contestants(ctx, contest, [contestant])
    await _rename(ctx, row, checked)
    log.info("contestants.renamed", contestant=str(contestant), by=organiser.user.id)
    return await _view(ctx, row, settings)


@action
async def remove_member(
    ctx: Context, organiser: Organiser, contest: ContestId, contestant: uuid.UUID, user_id: int
) -> Contestant | None:
    """None when that leaves a contestant with nobody and no submissions,
    which is deleted. The last member of a contestant that has submitted stays,
    since its results would have nobody. Needs the manager role at the
    contest.
    """
    settings = await _managed(ctx, organiser, contest)
    await guards._hold_people(ctx, contest, [user_id])
    await _hold_invites_into(ctx, [contestant])
    (row,) = await _hold_contestants(ctx, contest, [contestant])
    member = await membership(ctx, contest, user_id)
    if member is None or member.contestant_id != row.id:
        raise NotFound("That person is not in this contestant.")
    await _refuse_last(ctx, row, user_id, "Remove the contestant instead.")
    kept = await _take_out(ctx, row, member, settings)
    log.info(
        "contestants.member_removed",
        contestant=str(contestant),
        user_id=user_id,
        by=organiser.user.id,
    )
    return await _view(ctx, row, settings) if kept else None


@action
async def move_member(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    contestant: uuid.UUID,
    user_id: int,
    to: uuid.UUID,
) -> Contestant:
    """Answers with the contestant they are in now. The last member of a
    contestant that has submitted cannot move, since its results would have
    nobody. Needs the manager role at the contest.
    """
    settings = await _managed(ctx, organiser, contest)
    await roles.one_change_at_a_time(ctx, contest_scope(contest).org)
    await guards._hold_people(ctx, contest, [user_id])
    await _hold_invites_into(ctx, [contestant])
    held = {row.id: row for row in await _hold_contestants(ctx, contest, [contestant, to])}
    source, target = held[contestant], held[to]
    member = await membership(ctx, contest, user_id)
    if member is None or member.contestant_id != source.id:
        raise NotFound("That person is not in this contestant.")
    if source.id == target.id:
        return await _view(ctx, target, settings)
    registration.refuse_undecidable(target.status, registration.REGISTERED, "joined")
    if await roles.holds_role_in_contest(ctx, user_id, contest):
        raise IsOrganiser(
            "That person has a role at this contest, so they cannot be in a contestant."
        )
    await _refuse_last(ctx, source, user_id, "Move someone else in first.")
    rules.refuse_full(len(await member_ids(ctx, target.id)), settings.contestants.most)
    await _take_out(ctx, source, member, settings)
    await _join(ctx, target, settings, user_id, ORGANISER)
    log.info(
        "contestants.member_moved",
        contestant=str(contestant),
        to=str(to),
        user_id=user_id,
        by=organiser.user.id,
    )
    return await _view(ctx, target, settings)


async def _refuse_last(ctx: Context, row: ContestantRow, user_id: int, instead: str) -> None:
    if await member_ids(ctx, row.id) == [user_id] and await submitted(ctx, row):
        raise ContestantHasSubmissions(
            "That person is the last member of a contestant that has submitted, and its results "
            f"need someone in it. {instead}"
        )


@action
async def delete(
    ctx: Context, organiser: Organiser, contest: ContestId, contestant: uuid.UUID
) -> None:
    """Only a contestant that has submitted nothing. Needs the manager role at
    the contest.
    """
    await _managed(ctx, organiser, contest)
    people = await member_ids(ctx, contestant)
    await guards._hold_people(ctx, contest, people)
    await _hold_invites_into(ctx, [contestant])
    (row,) = await _hold_contestants(ctx, contest, [contestant])
    if not set(await member_ids(ctx, row.id)) <= set(people):
        # Someone joined between the first read and the hold, without their
        # own lock held here.
        raise ContestantChanged("This contestant changed in the meantime. Try again.")
    if await submitted(ctx, row):
        raise ContestantHasSubmissions(
            "This contestant has submitted, so it cannot be deleted: it is kept with its results."
        )
    await contestant_rows._close_to_all(ctx, row)
    await _end(ctx, row)
    log.info("contestants.deleted", contestant=str(contestant), by=organiser.user.id)

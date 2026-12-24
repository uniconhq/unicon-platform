import uuid
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.exc import IntegrityError

from unicon.db.tables import Contestant as ContestantRow
from unicon.db.tables import ContestantMember
from unicon.db.tables import Invite as InviteRow
from unicon.domain import contestants as rules
from unicon.domain.contestants import MemberStatus
from unicon.domain.definitions import Approval, ContestDefinition
from unicon.domain.errors import (
    ConfirmationRequired,
    ContestantNameRequired,
    ContestantNameTaken,
    ContestantsAlone,
    InContestant,
    NotFound,
)
from unicon.domain.ids import ContestId, WorkspaceId, new_id
from unicon.domain.invites import Grant, InviteStatus
from unicon.domain.live import Nudge, NudgeKind
from unicon.domain.registration import Qualified, Status
from unicon.domain.release import NONE
from unicon.log import get_logger
from unicon.runtime.context import AfterRollback, Context
from unicon.services.contestants import places
from unicon.services.contestants.queries import submitted, workspace_of
from unicon.services.contestants.records import NO_TEAM_NAME
from unicon.services.member_lookup import member_ids
from unicon.services.publications import timelines

log = get_logger(__name__)


def _new_name(settings: ContestDefinition, name: str | None) -> str | None:
    """Needed when the contest's contestants may be more than one person,
    refused when they are one each.
    """
    if settings.contestants.most == 1:
        if name is not None:
            raise ContestantsAlone(NO_TEAM_NAME)
        return None
    if name is None:
        raise ContestantNameRequired("Give the team a name.")
    return rules.checked_name(name)


async def _free_name(ctx: Context, contest: ContestId, username: str) -> str:
    """The person's username, or that with the first number after it that
    no contestant of the contest has, ignoring case.
    """
    taken: set[str | None] = set(
        (
            await ctx.db.scalars(
                select(func.lower(ContestantRow.name)).where(
                    ContestantRow.contest_id == contest, ContestantRow.name.is_not(None)
                )
            )
        ).all()
    )
    name, number = username, 1
    while name.lower() in taken:
        number += 1
        name = f"{username} ({number})"
    return name


async def _make(
    ctx: Context,
    contest: ContestId,
    name: str | None,
    user_id: int,
    qualified: Qualified,
    *,
    by: int | None,
) -> ContestantRow:
    if name is not None:
        await _refuse_taken(ctx, contest, name, None)
    row = ContestantRow(
        id=new_id(),
        contest_id=contest,
        name=name,
        status=Status.PENDING,
        registered_at=ctx.now,
        registered_by_user_id=by,
    )
    ctx.db.add(row)
    _add_member(ctx, row, user_id, qualified)
    await _flush_once(ctx)
    return row


async def _rename(ctx: Context, row: ContestantRow, name: str | None) -> None:
    if name is not None:
        await _refuse_taken(ctx, row.contest_id, name, row.id)
    row.name = name
    await _flush_once(ctx)


async def _refuse_taken(
    ctx: Context, contest: ContestId, name: str, other_than: uuid.UUID | None
) -> None:
    query = select(ContestantRow.id).where(
        ContestantRow.contest_id == contest, func.lower(ContestantRow.name) == name.lower()
    )
    if other_than is not None:
        query = query.where(ContestantRow.id != other_than)
    if await ctx.db.scalar(query.limit(1)) is not None:
        raise ContestantNameTaken(
            f"There is already a team called {name} in this contest. Choose another name."
        )


async def _flush_once(ctx: Context) -> None:
    """A name another contestant took in the same instant is refused as taken,
    and a person another change put in a contestant in the same instant as in
    one already.
    """
    try:
        async with ctx.db.begin_nested():
            await ctx.db.flush()
    except IntegrityError as exc:
        if "ix_contestants_contest_id_name" in str(exc.orig):
            raise ContestantNameTaken(
                "There is already a team with that name in this contest. Choose another name."
            ) from exc
        if "ix_contestant_members_one_contestant" in str(exc.orig):
            raise InContestant("That person has already entered this contest.") from exc
        raise


def _add_member(ctx: Context, row: ContestantRow, user_id: int, qualified: Qualified) -> None:
    ctx.db.add(
        ContestantMember(
            contestant_id=row.id,
            contest_id=row.contest_id,
            user_id=user_id,
            status=MemberStatus.MEMBER,
            joined_at=ctx.now,
            way=qualified.way,
            way_name=qualified.name,
            way_kind=qualified.kind,
            approval=qualified.approval,
            eligibility=qualified.eligibility,
        )
    )


async def _join(
    ctx: Context,
    row: ContestantRow,
    settings: ContestDefinition,
    user_id: int,
    qualified: Qualified,
) -> None:
    """Access to every part of its workspace first, then the member row,
    then the approval rule.
    """
    current = await member_ids(ctx, row.id)
    rules.refuse_full(len(current), settings.contestants.most)
    workspace = workspace_of(ctx, row)
    await ctx.adapters.workspaces.share_workspace(workspace, [*current, user_id])
    ctx.after_rollback(_shared_again(ctx, workspace, current))
    _add_member(ctx, row, user_id, qualified)
    await _flush_once(ctx)
    await _after_join(ctx, row, settings, qualified.approval)


async def _after_join(
    ctx: Context, row: ContestantRow, settings: ContestDefinition, joined: Approval
) -> None:
    """An approved contestant that someone joined by a way an organiser
    approves is pending again.
    """
    status = row.status
    if status is Status.PENDING:
        await _approve_if_due(ctx, row, settings)
    elif status is Status.APPROVED and joined is Approval.MANUAL:
        row.status = Status.PENDING
        row.decided_at = None
        row.decided_by_user_id = None
        row.reason = None
        await ctx.db.flush()
        log.info("contestants.pending_again", contestant=str(row.id))
    elif status is Status.APPROVED:
        await _let_in(ctx, row)


async def _approve_if_due(ctx: Context, row: ContestantRow, settings: ContestDefinition) -> None:
    """Whether someone just joined it or the member who held it back just left."""
    approvals = await ctx.db.scalars(
        select(ContestantMember.approval).where(
            ContestantMember.contestant_id == row.id, ContestantMember.status == MemberStatus.MEMBER
        )
    )
    if not rules.approved_on_its_own(settings, list(approvals)):
        return
    try:
        await refuse_unrevealing(ctx, row, settings)
    except ConfirmationRequired:
        # Nobody is there to answer, so an organiser approves it, and is asked.
        log.info("contestants.left_for_an_organiser", contestant=str(row.id))
        return
    await _approve(ctx, row, decided_by=None)


async def refuse_unrevealing(
    ctx: Context, row: ContestantRow, settings: ContestDefinition, *, confirm: bool = False
) -> None:
    """Ask before a pending contestant is approved with an extension that would
    let it submit after hidden results were shown: an approved contestant's
    extension moves the task's reveal back.
    """
    extension = timelines.of_contestant(row)
    if extension.length <= timedelta(0):
        return
    await timelines.refuse_extension(
        ctx,
        row.contest_id,
        settings,
        workspace_of(ctx, row),
        NONE,
        extension,
        confirm=confirm,
    )


async def _approve(ctx: Context, row: ContestantRow, *, decided_by: int | None) -> None:
    _decide(ctx, row, Status.APPROVED, decided_by=decided_by, reason=None)
    await ctx.db.flush()
    await _let_in(ctx, row)
    places.ahead_for(ctx, row.contest_id, row.id)
    log.info("contestants.approved", contestant=str(row.id), by=decided_by)


async def _let_in(ctx: Context, row: ContestantRow) -> None:
    """Its members' open live streams hear of the contest from now on."""
    for user_id in await member_ids(ctx, row.id):
        ctx.nudge(Nudge(NudgeKind.RESYNC, "", user=user_id))


def _decide(
    ctx: Context, row: ContestantRow, status: Status, *, decided_by: int | None, reason: str | None
) -> None:
    row.status = status
    row.decided_at = ctx.now
    row.decided_by_user_id = decided_by
    row.reason = reason


async def _take_out(
    ctx: Context, row: ContestantRow, member: ContestantMember, settings: ContestDefinition
) -> bool:
    """Access is taken away before the row is marked `left`, and the invites
    they sent into it are withdrawn; a contestant left with nobody and no
    submissions is deleted. Whether the contestant is still there. The caller
    holds the invites into it.
    """
    workspace = workspace_of(ctx, row)
    members = await member_ids(ctx, row.id)
    ctx.after_rollback(_shared_again(ctx, workspace, members))
    await _close(ctx, workspace, [member.user_id])
    member.status = MemberStatus.LEFT
    member.left_at = ctx.now
    await ctx.db.flush()
    await _withdraw(
        ctx,
        InviteRow.contestant_id == row.id,
        InviteRow.invited_by_user_id == member.user_id,
        InviteRow.grants == Grant.MEMBER,
    )
    if rules.emptied(len(await member_ids(ctx, row.id)), submitted=await submitted(ctx, row)):
        await _end(ctx, row)
        log.info("contestants.emptied", contestant=str(row.id))
        return False
    if row.status is Status.PENDING:
        await _approve_if_due(ctx, row, settings)
    return True


async def _end(ctx: Context, row: ContestantRow) -> None:
    """Its members' rows are kept `left`, with when, so each person's
    uploads afterwards are told from its.
    """
    await ctx.db.execute(
        update(ContestantMember)
        .where(
            ContestantMember.contestant_id == row.id, ContestantMember.status == MemberStatus.MEMBER
        )
        .values(status=MemberStatus.LEFT, left_at=ctx.now)
    )
    await _withdraw(ctx, InviteRow.contestant_id == row.id)
    await ctx.db.delete(row)
    await ctx.db.flush()


async def _withdraw(ctx: Context, *which: ColumnElement[bool]) -> None:
    await ctx.db.execute(
        update(InviteRow)
        .where(InviteRow.status == InviteStatus.PENDING, *which)
        .values(status=InviteStatus.WITHDRAWN, decided_at=ctx.now)
    )


def _shared_again(ctx: Context, workspace: WorkspaceId, user_ids: Sequence[int]) -> AfterRollback:
    """Puts the workspace back to the members it had before a change that
    gave or took access at the git host and then failed.
    """
    members = list(user_ids)

    async def share_again() -> None:
        await ctx.adapters.workspaces.share_workspace(workspace, members)
        log.info("contestants.access_restored", workspace=workspace, user_ids=members)

    return share_again


async def _close_to_all(ctx: Context, row: ContestantRow) -> None:
    workspace, members = workspace_of(ctx, row), await member_ids(ctx, row.id)
    if members:
        ctx.after_rollback(_shared_again(ctx, workspace, members))
        await _close(ctx, workspace, members)


async def _close(ctx: Context, workspace: WorkspaceId, user_ids: Sequence[int]) -> None:
    """What is in it is kept; someone whose account is gone has no access
    left to take.
    """
    try:
        await ctx.adapters.workspaces.close_workspace(workspace, list(user_ids))
    except NotFound:
        log.info("contestants.account_gone", workspace=workspace)
        return
    log.info("contestants.closed", workspace=workspace, user_ids=list(user_ids))

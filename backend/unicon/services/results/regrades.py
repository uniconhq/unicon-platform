"""What a regrade of many changed, for the organisers.

A regrade is read per submission by its latest attempt of it, set beside the
result that counted when the regrade began. A task's latest regrade stays on
the contest's page until a newer one replaces it or an organiser dismisses it:
a summary that went on a timer would hide a broken checker from an organiser
who was away.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import defer

from unicon.db.tables import Grading, Regrade, Submission
from unicon.db.tables.gradings import FRONT, GRADING, SCORE
from unicon.domain.definitions import ContestDefinition
from unicon.domain.errors import NotFound, PortError
from unicon.domain.grading import UNFINISHED, GradingStatus
from unicon.domain.ids import ContestId, PublicationId, TaskId
from unicon.domain.leaderboard_task_check import leaderboards_of
from unicon.domain.leaderboards import Counted
from unicon.domain.names import WorkspaceOwner
from unicon.domain.regrades import (
    GRADED,
    ChangeKind,
    Compared,
    LeaderboardDiff,
    RegradeCause,
    ValueChange,
    change_of,
    counted,
    counted_under,
    leaderboard_diff,
    run_changes,
)
from unicon.domain.roles import Role, contest_id_of, contest_scope, holds, task_scope
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import contestants, grading, names
from unicon.services.access import Organiser, require
from unicon.services.grading import FeedEntry, GradingRecord
from unicon.services.publications import contestant_view, task_files, timelines
from unicon.services.results import entries, leaderboards, scores

log = get_logger(__name__)

NO_SUCH_REGRADE = "There is no such regrade."
UNREAD_TASK = "The task or its contest no longer reads, so its regrade cannot be summed up."


@dataclass(frozen=True, slots=True)
class Summary:
    """A task's latest regrade of many as the contest's page shows it. The
    letter is none once the contest no longer lists the task.
    """

    id: uuid.UUID
    task: TaskId
    task_name: str | None
    label: str | None
    cause: RegradeCause
    publication: PublicationId
    started_at: datetime
    started_by: int | None
    started_by_name: str | None
    total: int
    graded: int
    running: bool
    counts: Mapping[ChangeKind, int]
    may_manage: bool


@dataclass(frozen=True, slots=True)
class SubmissionChange:
    """One submission a task's regrade changed, whose it is and the name they
    are shown under, empty when the git host gives none."""

    grading: uuid.UUID
    owner: WorkspaceOwner
    name: str
    number: int
    values: tuple[ValueChange, ...]


@dataclass(frozen=True, slots=True)
class RunSummary:
    """A task's regrade by what it changed. Leaderboards are none for an
    organiser who does not manage the contest."""

    id: uuid.UUID
    task: TaskId
    cause: RegradeCause
    publication: PublicationId
    total: int
    running: int
    failed: int
    unread: int
    changed: tuple[SubmissionChange, ...]
    more_changed: int
    leaderboards: tuple[LeaderboardDiff, ...] | None


CHANGED_SHOWN = 100
"""The most submissions a task's regrade summary lists; the rest are counted."""


@dataclass(frozen=True, slots=True)
class _Taken:
    """One submission a regrade took: its own latest row of it, an attempt
    or a score row of the grading it scored again."""

    own: Grading
    row: Grading
    earlier: Grading | None


@dataclass(frozen=True, slots=True)
class _Read:
    """One submission of a regrade."""

    row: Grading
    compared: Compared


@action
async def latest(ctx: Context, organiser: Organiser, contest: ContestId) -> tuple[Summary, ...]:
    """`Forbidden` for someone holding no role in the contest."""
    observed = grading.observed_tasks(organiser, contest)
    query = select(Regrade).where(
        Regrade.task_id.startswith(f"{contest}/", autoescape=True)
        if observed is None
        else Regrade.task_id.in_(sorted(observed))
    )
    newest: dict[str, Regrade] = {}
    for row in await ctx.db.scalars(query.order_by(Regrade.started_at.desc(), Regrade.id.desc())):
        newest.setdefault(row.task_id, row)
    shown = [row for row in newest.values() if row.dismissed_at is None]
    if not shown:
        return ()
    tasks = await names.names_of(ctx, {row.task_id for row in shown})
    settings = await _settings(ctx, contest)
    found: list[Summary] = []
    for row in sorted(shown, key=lambda each: (each.started_at, each.id), reverse=True):
        read = await _read(ctx, row)
        changes = [each.compared.change for each in read]
        name = tasks.get(row.task_id)
        found.append(
            Summary(
                id=row.id,
                task=row.task_id,
                task_name=name,
                label=settings.label_of(name) if settings is not None and name else None,
                cause=row.cause,
                publication=row.publication_id,
                started_at=row.started_at,
                started_by=row.started_by,
                started_by_name=(
                    await contestants.username_of(ctx, row.started_by) or None
                    if row.started_by is not None
                    else None
                ),
                total=len(read),
                graded=sum(1 for change in changes if change in GRADED),
                running=ChangeKind.RUNNING in changes,
                counts=counted(changes),
                may_manage=holds(organiser.grants, task_scope(row.task_id), Role.MANAGER),
            )
        )
    return tuple(found)


@action
async def dismiss(ctx: Context, organiser: Organiser, task: TaskId, regrade: uuid.UUID) -> None:
    """Take the task's regrade off the contest's page, for everyone.
    `NotFound` for a regrade of another task.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    row = await ctx.db.get(Regrade, regrade, with_for_update=True)
    if row is None or row.task_id != task:
        raise NotFound(NO_SUCH_REGRADE)
    if row.dismissed_at is None:
        row.dismissed_at = ctx.now
        row.dismissed_by = organiser.user.id
        await ctx.db.flush()
        log.info("regrades.dismissed", regrade=str(regrade), user_id=organiser.user.id)


@action
async def gradings_of(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    regrade: uuid.UUID,
    *,
    change: ChangeKind | None = None,
    user: str | None = None,
    contestant: uuid.UUID | None = None,
    limit: int = 100,
) -> tuple[FeedEntry, ...]:
    """One per submission, its latest attempt of the regrade, never more
    than 500. A regrade of a task the organiser does not observe gives none.
    `Forbidden` for someone holding no role in the contest.
    """
    observed = grading.observed_tasks(organiser, contest)
    row = await ctx.db.get(Regrade, regrade)
    if (
        row is None
        or contest_id_of(task_scope(row.task_id)) != contest
        or (observed is not None and row.task_id not in observed)
    ):
        return ()
    whose = await grading.narrowed(ctx, contest, user=user, contestant=contestant)
    if whose is None:
        return ()
    found = await _read(ctx, row)
    kept: set[uuid.UUID] | None = None
    if whose:
        ids = sorted(each.row.id for each in found)
        kept = set(await ctx.db.scalars(select(Grading.id).where(Grading.id.in_(ids), *whose)))
    read = [
        each
        for each in found
        if (kept is None or each.row.id in kept)
        and (change is None or each.compared.change is change)
    ]
    read.sort(key=lambda each: (each.row.queued_at, each.row.id), reverse=True)
    read = read[: max(1, min(limit, grading.LIST_LIMIT))]
    rows = [each.row for each in read]
    records: list[GradingRecord] = [
        replace(record, change=each.compared)
        for record, each in zip(await grading.records(ctx, rows), read, strict=True)
    ]
    return await grading.entries(ctx, organiser, contest, records)


@action
async def run_summary(
    ctx: Context, organiser: Organiser, task: TaskId, regrade: uuid.UUID
) -> RunSummary:
    """What a task's regrade changed, for a manager of the task. A
    submission whose earlier result counted under a publication that no
    longer reads is counted, never listed as changing everything. Both sides
    are worked out on read, with the extensions and marks as they stand now,
    so nothing is stored. The leaderboards are a contest manager's or admin's
    alone, since a leaderboard diff shows every cell.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    row = await ctx.db.get(Regrade, regrade)
    if row is None or row.task_id != task:
        raise NotFound(NO_SUCH_REGRADE)
    contest = contest_id_of(task_scope(task))
    settings = await _settings(ctx, contest)
    current = await contestant_view.task(ctx, task, settings) if settings is not None else None
    if settings is None or current is None:
        raise NotFound(UNREAD_TASK)
    cause, against = row.cause, row.publication_id
    then = await _as_of(ctx, current, counted_under(cause, against, current.publications))
    now = await _as_of(ctx, current, against) or current
    taken = await _taken(ctx, row.id)
    owners = {
        each.row.submission.workspace_id: ctx.adapters.workspaces.owner_of(
            each.row.submission.workspace_id
        )
        for each in taken
    }
    extensions = await timelines.of_owners(ctx, set(owners.values()))
    marks = await entries.entered_for(ctx, task, [each.row.submission_id for each in taken])
    score_rows = await scores.score_rows(
        ctx, [grading for each in taken for grading in (each.row, each.earlier) if grading]
    )
    before_pick, after_pick = leaderboards.regrade_picks(row.id, row.started_at)
    running = failed = unread = 0
    regrading: dict[WorkspaceOwner, list[Counted]] = {}
    changed: list[tuple[Grading, WorkspaceOwner, tuple[ValueChange, ...]]] = []
    for each in sorted(
        taken, key=lambda one: (one.row.submission.submitted_at, one.row.submission_id)
    ):
        submission = each.row.submission
        owner = owners[submission.workspace_id]
        if each.own.status in UNFINISHED:
            running += 1
            regrading.setdefault(owner, []).append(Counted(current.name, submission.number))
            continue
        if not grading.has_result(each.own):
            failed += 1
            continue
        if each.earlier is not None and then is None:
            # Its result counted under a publication that no longer reads,
            # so there is nothing to compare it with.
            unread += 1
            continue
        scored = partial(
            scores.run_scored,
            ctx,
            settings=settings,
            extension=extensions[owner],
            marks=marks[submission.id],
        )
        after = await scored(
            current=now, row=each.row, scored=after_pick(score_rows.get(each.row.id, []))
        )
        before = (
            await scored(
                current=then,
                row=each.earlier,
                scored=before_pick(score_rows.get(each.earlier.id, [])),
            )
            if each.earlier is not None and then is not None
            else None
        )
        found = run_changes(
            before.whole if before is not None else None,
            after.whole,
            before.held.value_colours if before is not None else {},
            after.held.value_colours,
        )
        if found:
            changed.append((each.row, owner, found))
    shown = changed[:CHANGED_SHOWN]
    whose = await leaderboards.names_of(ctx, [owner for _, owner, _ in shown])
    diffs = (
        await _leaderboard_diffs(
            ctx,
            contest,
            settings,
            row,
            then,
            now,
            {owner: tuple(each) for owner, each in regrading.items()},
        )
        if holds(organiser.grants, contest_scope(contest), Role.MANAGER)
        else None
    )
    return RunSummary(
        id=row.id,
        task=task,
        cause=cause,
        publication=against,
        total=len(taken),
        running=running,
        failed=failed,
        unread=unread,
        changed=tuple(
            SubmissionChange(row.id, owner, whose.get(owner, ""), row.submission.number, values)
            for row, owner, values in shown
        ),
        more_changed=max(0, len(changed) - CHANGED_SHOWN),
        leaderboards=diffs,
    )


async def _as_of(
    ctx: Context, current: contestant_view.PublishedTask, publication: PublicationId
) -> contestant_view.PublishedTask | None:
    """None when it is gone or its settings no longer read."""
    found = next((each for each in current.publications if each.id == publication), None)
    if found is None:
        return None
    if found.id == current.publication.id:
        return current
    definition = await task_files.definition_at(ctx, current.id, found.version)
    if definition is None:
        return None
    return replace(current, publication=found, definition=definition)


async def _leaderboard_diffs(
    ctx: Context,
    contest: ContestId,
    settings: ContestDefinition,
    regrade: Regrade,
    then: contestant_view.PublishedTask | None,
    now: contestant_view.PublishedTask,
    regrading: Mapping[WorkspaceOwner, tuple[Counted, ...]],
) -> tuple[LeaderboardDiff, ...]:
    """Each leaderboard that reads the regrade's task, directly or through
    another leaderboard's column. When `then` no longer reads, each
    leaderboard is given `unread`, with no rows."""
    checked = leaderboards_of(settings)
    keys = [key for key in checked.reading(now.name) if key in checked.readable]
    if not keys:
        return ()
    if then is None:
        return tuple(
            LeaderboardDiff(key, leaderboard.title_or(key), (), leaderboard.sort, (), unread=True)
            for key, leaderboard in settings.leaderboards.items()
            if key in keys
        )
    before_side, after_side = leaderboards.regrade_sides(
        regrade.id, regrade.started_at, now.id, then, now
    )
    before = await leaderboards.worked_out(ctx, contest, settings, keys, before_side)
    after = await leaderboards.worked_out(ctx, contest, settings, keys, after_side)
    return tuple(
        leaderboard_diff(was, now_, regrading) for was, now_ in zip(before, after, strict=True)
    )


async def _settings(ctx: Context, contest: ContestId) -> ContestDefinition | None:
    """None when they do not read or Forgejo does not answer."""
    try:
        return await contestant_view.contest(ctx, contest)
    except PortError:
        return None


async def _read(ctx: Context, regrade: Regrade) -> list[_Read]:
    found: list[_Read] = []
    for each in await _taken(ctx, regrade.id, results=False):
        status = each.own.status
        before = each.earlier.attempt if each.earlier is not None else None
        if status in UNFINISHED:
            compared = Compared(ChangeKind.RUNNING, before, None)
        elif status is GradingStatus.OVER_LIMIT:
            compared = Compared(ChangeKind.OVER_LIMIT, before, None)
        elif not grading.has_result(each.own):
            compared = Compared(ChangeKind.FAILED, before, None)
        else:
            compared = Compared(change_of(before), before, each.row.attempt)
        found.append(_Read(each.row, compared))
    return found


async def _taken(ctx: Context, regrade: uuid.UUID, *, results: bool = True) -> list[_Taken]:
    """One it only scored again is read by its latest score row of the
    grading it scored. Without `results` no grading's `result` is read, as in
    `submissions_of`."""
    read = select(Grading) if results else select(Grading).options(defer(Grading.result))
    mine = list(
        await ctx.db.scalars(
            read.where(
                Grading.regrade_id == regrade,
                or_(FRONT, and_(Grading.pipeline == SCORE, Grading.scored_check.is_(None))),
            )
        )
    )
    ours: dict[str, list[Grading]] = {}
    for row in mine:
        if row.pipeline == GRADING:
            ours.setdefault(row.submission_id, []).append(row)
    graded = {row.id for rows in ours.values() for row in rows}
    # A score row of an attempt the regrade made is that attempt's.
    rescored: dict[uuid.UUID, list[Grading]] = {}
    for row in mine:
        if row.pipeline == SCORE and row.scored_id not in graded:
            assert row.scored_id is not None
            rescored.setdefault(row.scored_id, []).append(row)
    taken: dict[str, _Taken] = {}
    for submission in await grading.submissions_of(
        ctx, Submission.id.in_(sorted(ours)), results=results
    ):
        rows = ours[submission.id]
        first = min(row.attempt for row in rows)
        newest = max(rows, key=lambda row: row.attempt)
        earlier = grading.latest_with_result(
            each for each in submission.gradings if each.attempt < first
        )
        taken[submission.id] = _Taken(newest, newest, earlier)
    for row in await ctx.db.scalars(read.where(Grading.id.in_(sorted(rescored)))):
        own = max(rescored[row.id], key=lambda each: each.attempt)
        taken[row.submission_id] = _Taken(own, row, row)
    return list(taken.values())

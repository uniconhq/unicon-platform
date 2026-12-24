from collections.abc import Sequence

from sqlalchemy import select

from unicon.db.tables import Grading, Regrade, Submission
from unicon.domain.grading import GradingStatus
from unicon.domain.ids import PublicationId, TaskId, new_id
from unicon.domain.regrades import RegradeCause
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services.grading.attempts import next_attempt, queue_score, stop
from unicon.services.grading.records import Rejudged
from unicon.services.grading.rows import cancelled_by_manager, submissions_of, unfinished
from unicon.services.grading.submission_limit import task_limit, without_room
from unicon.services.publications import contestant_view

log = get_logger(__name__)


def _regraded(submissions: Sequence[Submission]) -> list[Grading]:
    """The latest attempt of each submission, except one a manager cancelled."""
    latest = [each.gradings[-1] for each in submissions]
    return [row for row in latest if not cancelled_by_manager(row)]


async def behind(ctx: Context, task: TaskId, publication: PublicationId) -> bool:
    """Whether the task's submissions were never graded again against
    `publication`, so a save that stopped before its regrade is told apart
    from one whose regrade found nothing to do.
    """
    recorded = await ctx.db.scalar(
        select(Regrade.id)
        .where(Regrade.task_id == task, Regrade.publication_id == publication)
        .limit(1)
    )
    if recorded is not None:
        return False
    made = await submissions_of(ctx, Submission.task_id == task, results=False)
    return any(row.publication_id != publication for row in _regraded(made))


async def to_regrade(
    ctx: Context, task: TaskId, *, limit: int | None = None, scores: bool = False
) -> tuple[int, int]:
    """How many submissions `regrade` would grade again, and how many it
    would score again instead, chosen as it chooses them. What a save's
    confirmation says it will cost.
    """
    made = await submissions_of(ctx, Submission.task_id == task, results=False)
    regraded = _regraded(made)
    scored = sum(1 for row in regraded if scores and row.status == GradingStatus.DONE)
    if limit is None:
        limit = await task_limit(ctx, task)
    if limit is None:
        return len(regraded) - scored, scored
    refused = without_room(made, {row.submission_id for row in regraded}, limit)
    return len(regraded) - len(refused) - scored, scored


async def regrade(
    ctx: Context,
    task: TaskId,
    publication: PublicationId,
    *,
    cause: RegradeCause,
    by: int | None,
    limit: int,
    scores: bool = False,
) -> Rejudged:
    """A new attempt of every submission's latest attempt to the task,
    against `publication`, for a rejudge or a save that changes how the task
    grades. One still being graded against another publication is cancelled
    first; one against `publication` is left to finish. A submission a manager
    cancelled is left as it is.

    A submission with no result is graded again only while its contestant has
    room under `limit`: a delayed one with no room gets an attempt ended
    `over_limit` at once. Each new attempt runs every step again. With
    `scores`, a latest attempt that is `done` is scored again instead.

    It answers without waiting for the new attempts' pipelines to start, which
    may be thousands; they start a few at a time after it.
    """
    submissions = await submissions_of(ctx, Submission.task_id == task, lock=True, results=False)
    released = await contestant_view.results_released(ctx, task)
    regraded = _regraded(submissions)
    refused = without_room(submissions, {row.submission_id for row in regraded}, limit)
    made: list[Grading] = []
    left_running = 0
    for row in regraded:
        if unfinished(row) and row.publication_id == publication:
            left_running += 1
        elif not (row.submission_id in refused and row.status == GradingStatus.OVER_LIMIT):
            made.append(row)
    if not made:
        log.info("gradings.rejudged", task=task, publication=publication, queued=0)
        return Rejudged(task, publication, 0, 0, left_running)
    recorded = Regrade(
        id=new_id(),
        task_id=task,
        publication_id=publication,
        cause=cause,
        started_by=by,
        started_at=ctx.now,
    )
    ctx.db.add(recorded)
    queued = rescored = cancelled = over_limit = 0
    for row in made:
        if scores and row.status == GradingStatus.DONE:
            await queue_score(ctx, row, publication, regrade=recorded.id, starts="behind")
            rescored += 1
            continue
        if unfinished(row):
            await stop(ctx, row)
            cancelled += 1
        over = limit if row.submission_id in refused else None
        await next_attempt(
            ctx,
            row,
            publication,
            regrade=recorded.id,
            over_limit=over,
            released_split=released,
            starts="behind",
        )
        if over is None:
            queued += 1
        else:
            over_limit += 1
    await ctx.db.flush()
    log.info(
        "gradings.rejudged",
        task=task,
        publication=publication,
        regrade=str(recorded.id),
        cause=cause.value,
        queued=queued,
        rescored=rescored,
        cancelled=cancelled,
        left_running=left_running,
        over_limit=over_limit,
    )
    return Rejudged(
        task,
        publication,
        queued,
        cancelled,
        left_running,
        over_limit,
        rescored=rescored,
        regrade=recorded.id,
    )

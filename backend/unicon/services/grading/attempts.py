"""New gradings and stopped ones: the first attempt, the next one, the score
of a grading, and stopping one that something newer replaces. Whoever calls
holds the task (`locks.hold_task`), so attempts are numbered once.
"""

import uuid
from typing import Literal

from sqlalchemy import select

from unicon.db.tables import Grading, Submission
from unicon.db.tables.gradings import GRADING, SCORE
from unicon.domain.errors import PortError
from unicon.domain.grading import UNFINISHED, GradingStatus
from unicon.domain.ids import PublicationId, TaskId, new_id
from unicon.domain.run_plan import PipelineKind
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services.grading.rows import changed, finish, unfinished

log = get_logger(__name__)

type Starts = Literal["at once", "behind", "by the sweep"]
"""When a new grading is started, once its unit of work commits. Nobody's
answer waits for it: someone's own goes at once, a rejudge's many go `behind`
in a line of their own, and the sweep takes one a minute later."""


def add_grading(
    ctx: Context,
    *,
    task: TaskId,
    publication: PublicationId,
    attempt: int = 1,
    submission: Submission | None = None,
    saved_by: int | None = None,
    automatic: bool = False,
    regrade: uuid.UUID | None = None,
    over_limit: int | None = None,
    pipeline: PipelineKind = GRADING,
    released_split: bool = False,
    scored: uuid.UUID | None = None,
    scored_check: int | None = None,
    starts: Starts = "at once",
) -> Grading:
    """A new `queued` grading, started as `starts` says; a start that is lost
    leaves the row `queued`, which the sweep starts. With `over_limit` it is
    ended `over_limit` at once and nothing runs.
    """
    row = Grading(
        id=new_id(),
        task_id=task,
        submission=submission,
        saved_by=saved_by,
        publication_id=publication,
        attempt=attempt,
        status=GradingStatus.QUEUED,
        queued_at=ctx.now,
        automatic=automatic,
        regrade_id=regrade,
        pipeline=pipeline,
        released_split=released_split,
        scored_id=scored,
        scored_check=scored_check,
    )
    ctx.db.add(row)
    if over_limit is not None:
        row.submission_limit = over_limit
        finish(ctx, row, GradingStatus.OVER_LIMIT)
        return row
    changed(ctx, row)
    _start_after(ctx, row.id, starts)
    return row


def _start_after(ctx: Context, grading: uuid.UUID, starts: Starts) -> None:
    async def start_it(later: Context) -> None:
        # Here and not above: a start that is refused ends the grading, and an
        # end may add the next attempt.
        from unicon.services.grading.starting import start

        await start(later, grading)

    match starts:
        case "at once":
            ctx.in_background(start_it)
        case "behind":
            ctx.in_background(start_it, behind=True)
        case "by the sweep":
            pass


async def next_attempt(
    ctx: Context,
    row: Grading,
    publication: PublicationId,
    *,
    automatic: bool = False,
    regrade: uuid.UUID | None = None,
    over_limit: int | None = None,
    released_split: bool | None = None,
    starts: Starts = "at once",
) -> Grading:
    """`row` is the latest attempt. What scored it no longer counts, so its
    unfinished score rows are stopped."""
    await stop_scores(ctx, row)
    return add_grading(
        ctx,
        task=row.task_id,
        publication=publication,
        attempt=row.attempt + 1,
        submission=row.submission,
        saved_by=row.saved_by,
        automatic=automatic,
        regrade=regrade or row.regrade_id,
        over_limit=over_limit,
        pipeline=row.pipeline,
        released_split=row.released_split if released_split is None else released_split,
        scored=row.scored_id,
        scored_check=row.scored_check,
        starts=starts,
    )


async def queue_score(
    ctx: Context,
    row: Grading,
    publication: PublicationId,
    *,
    check: int | None = None,
    regrade: uuid.UUID | None = None,
    starts: Starts = "at once",
) -> Grading:
    """A score of the grading `row`, or of its check `check`, in place of any
    still unfinished."""
    last = await ctx.db.scalar(
        select(Grading)
        .where(
            Grading.pipeline == SCORE,
            Grading.scored_id == row.id,
            Grading.scored_check.is_not_distinct_from(check),
        )
        .order_by(Grading.attempt.desc())
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if last is not None:
        if unfinished(last):
            await stop(ctx, last)
        return await next_attempt(ctx, last, publication, regrade=regrade, starts=starts)
    return add_grading(
        ctx,
        task=row.task_id,
        publication=publication,
        regrade=regrade,
        pipeline=SCORE,
        released_split=row.released_split,
        scored=row.id,
        scored_check=check,
        starts=starts,
    )


async def stop(ctx: Context, row: Grading) -> None:
    """Cancel an unfinished grading, held by the caller, that a rejudge or a
    later save replaces, its pipeline and its unfinished scores with it."""
    finish(ctx, row, GradingStatus.CANCELLED)
    clear_up(ctx, row)
    await stop_scores(ctx, row)


async def stop_scores(ctx: Context, row: Grading) -> None:
    scores = await ctx.db.scalars(
        select(Grading)
        .where(
            Grading.pipeline == SCORE,
            Grading.scored_id == row.id,
            Grading.status.in_(UNFINISHED),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for each in scores.all():
        finish(ctx, each, GradingStatus.CANCELLED)
        clear_up(ctx, each)


def clear_up(ctx: Context, row: Grading) -> None:
    """Once the grading's end is committed, free the machine that still runs
    it, and delete its token, which Forgejo keeps in its event of the
    pipeline; the sweep deletes one that stays. A pipeline that is not
    cancelled only wastes a machine's time, since nobody reads it: that goes
    too for one whose start's answer was lost, as its id was never kept."""
    if row.pipeline_id is None:
        return
    grading, task, pipeline = row.id, row.task_id, row.pipeline_id
    status, holds_token = row.status, row.submission_id is not None

    async def clear(later: Context) -> None:
        try:
            if status is not GradingStatus.DONE:
                await later.adapters.grading.cancel(task, pipeline)
            if holds_token:
                await later.adapters.grading.drop_token(grading)
        except PortError as exc:
            log.warning(
                "gradings.not_cleared_up",
                grading=str(grading),
                pipeline=pipeline,
                error=type(exc).__name__,
            )

    # A rejudge may stop thousands at once.
    ctx.in_background(clear, behind=status is GradingStatus.CANCELLED)

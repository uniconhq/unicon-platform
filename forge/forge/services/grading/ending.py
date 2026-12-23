"""The one place a grading ends. In one unit of work, under the task's lock,
its end is recorded and what follows it is done: a failure's retry, the score
of a grading, the end of a save whose checks are scored, and the publication a
passed check lets go live. When any of it fails nothing is recorded, and the
next sweep reads the pipeline and ends it again.
"""

import uuid
from itertools import batched

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on

from forge.db.tables import Grading
from forge.db.tables.gradings import GRADING, SAVE, SCORE
from forge.domain.grading import GradingStatus
from forge.domain.ids import PipelineId
from forge.domain.regrades import RegradeCause
from forge.domain.step_data import all_passed
from forge.log import get_logger
from forge.runtime.context import Context
from forge.services import locks
from forge.services.entrants import places
from forge.services.grading.attempts import Starts, clear_up, next_attempt, queue_score
from forge.services.grading.concluding import Ending, conclude_scored
from forge.services.grading.regrading import regrade
from forge.services.grading.rows import changed, find, finish, unfinished
from forge.services.grading.submission_limit import over_limit
from forge.services.publications import entrant_view

log = get_logger(__name__)

OUTPUTS_AT_ONCE = 5
"""How many step outputs are written out for the database in one go, during
which no request runs. One may hold megabytes."""


async def end(
    ctx: Context,
    grading: uuid.UUID,
    ending: Ending,
    *,
    pipeline: PipelineId | None,
) -> None:
    """End the grading as `ending` says its `pipeline` did, none for one that
    was never started. One that has ended meanwhile, or whose pipeline is
    another, stays as it is, so whoever comes second changes nothing.
    """
    found = await find(ctx, grading)
    if found is None:
        return
    task = found.task_id
    await locks.hold_task(ctx, task, shared=not _of_a_save(found))
    if found.pipeline == GRADING and ending.error is not None:
        # Its retry may take one of the workspace's places.
        await locks.hold_submits(ctx, found.submission.workspace_id, task)
    row = await find(ctx, grading, lock=True)
    if row is None or not unfinished(row) or row.result is not None or row.pipeline_id != pipeline:
        return
    for some in batched(ending.outputs, OUTPUTS_AT_ONCE, strict=False):
        ctx.db.add_all(some)
        await ctx.db.flush()
    if row.pipeline == SAVE and ending.scores:
        await _wait_for_scores(ctx, row, ending)
    else:
        await _end(ctx, row, ending)


def _of_a_save(row: Grading) -> bool:
    """Whether the row's end may make a publication live, which no submit may
    land in the middle of."""
    return row.pipeline == SAVE or row.scored_check is not None


async def _wait_for_scores(ctx: Context, row: Grading, ending: Ending) -> None:
    """The save row stays `running` with its result, until its last check's
    score ends it."""
    row.result = ending.result
    row.status = GradingStatus.RUNNING
    changed(ctx, row)
    for check in ending.scores:
        await queue_score(ctx, row, row.publication_id, check=check, starts="behind")
    log.info("gradings.checks_to_score", grading=str(row.id), checks=len(ending.scores))


async def _end(ctx: Context, row: Grading, ending: Ending) -> None:
    row.result = ending.result
    status = GradingStatus.DONE if ending.error is None else GradingStatus.SYSTEM_ERROR
    finish(ctx, row, status, error=ending.error)
    say = log.info if ending.error is None else log.warning
    say("gradings.ended", grading=str(row.id), status=status.value, error=ending.error)
    # A pipeline that failed is cancelled though it is over: a machine that died
    # leaves its later jobs blocked for good.
    clear_up(ctx, row)
    if ending.error is not None:
        if ending.retried and ctx.settings.retry_failed and not row.automatic:
            await _retry(ctx, row)
    elif ending.scores:
        await queue_score(
            ctx,
            row,
            row.publication_id,
            regrade=row.regrade_id,
            starts="behind",
        )
    if row.pipeline == SCORE:
        await _scored(ctx, row)
    elif row.pipeline == SAVE and passed(row):
        await _go_live(ctx, row)


async def _retry(ctx: Context, row: Grading) -> None:
    """The platform's own retry, once. One whose pipeline never started waits
    for the sweep, so what refused it has a minute to pass."""
    over = await over_limit(ctx, row)
    starts: Starts = "behind" if row.pipeline_id is not None else "by the sweep"
    made = await next_attempt(
        ctx,
        row,
        row.publication_id,
        automatic=True,
        over_limit=over,
        starts=starts,
    )
    log.info(
        "gradings.retried_by_itself",
        grading=str(row.id),
        attempt=made.attempt,
        over_limit=over is not None,
    )


async def _scored(ctx: Context, score: Grading) -> None:
    """A score row ended: the grading it scores has new values, or the save
    whose check it scores ends too, once it was the last."""
    assert score.scored_id is not None
    if score.scored_check is None:
        scored = await find(ctx, score.scored_id)
        assert scored is not None
        changed(ctx, scored)
        return
    save = await find(ctx, score.scored_id, lock=True)
    assert save is not None
    latest = (
        await ctx.db.scalars(
            select(Grading)
            .where(Grading.pipeline == SCORE, Grading.scored_id == save.id)
            .order_by(Grading.scored_check, Grading.attempt.desc())
            .ext(distinct_on(Grading.scored_check))
        )
    ).all()
    if unfinished(save) and not any(unfinished(each) for each in latest):
        await _end(ctx, save, await conclude_scored(ctx, save, latest))


def passed(row: Grading) -> bool:
    """Whether a save row's check lets its publication go live."""
    return row.status == GradingStatus.DONE and all_passed(row.result)


async def _go_live(ctx: Context, row: Grading) -> None:
    """The publication a save row checked is the task's from now on, unless a
    later save published one that needed no check and then failed. The task's
    submissions are graded again when its publication changes how it grades,
    and its first starts making its entrants' places to submit."""
    row.live_at = ctx.now
    task = row.task_id
    current = await entrant_view.task(ctx, task)
    if current is None:
        return
    log.info("gradings.publication_live", task=task, publication=row.publication_id)
    if len(current.publications) == 1:
        places.ahead_at(ctx, task)
    if current.publication.grading_changed:
        await regrade(
            ctx,
            task,
            current.publication.id,
            cause=RegradeCause.SAVE,
            by=row.saved_by,
            limit=current.definition.submissions.max,
            scores=current.publication.scores_only,
        )

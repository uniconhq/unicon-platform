import uuid
from collections.abc import Sequence

from sqlalchemy import select

from unicon.db.tables import Grading
from unicon.db.tables.gradings import GRADING, SCORE
from unicon.domain.errors import Conflict, NotFound, UniconError, WrongStatus, refuse
from unicon.domain.grading import (
    FINISHED,
    STATUS_WORDS,
    GradingStatus,
    cancel_reason,
)
from unicon.domain.ids import TaskId
from unicon.domain.regrades import RegradeCause
from unicon.domain.roles import Role, holds, task_scope
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import locks
from unicon.services.access import Organiser, require
from unicon.services.grading.attempts import next_attempt, queue_score
from unicon.services.grading.records import NO_SUCH_GRADING, GradingRecord, Rejudged
from unicon.services.grading.regrading import regrade
from unicon.services.grading.rows import (
    cancelled_by_manager,
    find,
    finish,
    has_result,
    latest_with_result,
    previous_with_result,
    unfinished,
)
from unicon.services.grading.submission_limit import over_limit
from unicon.services.publications import contestant_view

log = get_logger(__name__)

OWN_SCORING = Grading.scored_check.is_(None)
"""The score rows of a grading's own runs, not a check's."""


def record(
    row: Grading,
    *,
    latest: bool,
    last_good: int | None = None,
    retry_limit: int | None = None,
    scored: bool = False,
) -> GradingRecord:
    """The grading as an organiser reads it. `last_good` is kept only on a
    latest attempt that has no result itself, since that is when it counts;
    `retry_limit` is the `submissions.max` a retry of it now would end over.
    """
    status = row.status
    return GradingRecord(
        id=row.id,
        task=row.task_id,
        workspace=row.submission.workspace_id,
        submission_number=row.submission.number,
        submitted_at=row.submission.submitted_at,
        publication=row.publication_id,
        attempt=row.attempt,
        latest=latest,
        submitted_by=row.submission.submitted_by,
        status=status,
        error=row.error,
        result=row.result,
        queued_at=row.queued_at,
        dispatched_at=row.dispatched_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        cancel_reason=row.cancel_reason,
        automatic=row.automatic,
        last_good=last_good if latest and not has_result(row) else None,
        limit=row.submission_limit if status is GradingStatus.OVER_LIMIT else None,
        retry_limit=retry_limit if latest else None,
        regrade=row.regrade_id,
        scored=scored,
    )


async def _held(
    ctx: Context, organiser: Organiser, grading: uuid.UUID
) -> tuple[Grading, list[Grading]]:
    """The grading and every attempt of its submission, the task held alone
    and the rows locked. `NotFound` for one whose task the organiser does not
    observe, and for a save's or a score row, which no organiser acts on.
    """
    found = await find(ctx, grading)
    if found is None or found.pipeline != GRADING:
        raise NotFound(NO_SUCH_GRADING)
    task = found.task_id
    if not holds(organiser.grants, task_scope(task), Role.OBSERVER):
        raise NotFound(NO_SUCH_GRADING)
    require(organiser, task_scope(task), Role.MANAGER)
    await locks.hold_task(ctx, task)
    attempts = await ctx.db.scalars(
        select(Grading)
        .where(Grading.submission_id == found.submission_id, Grading.pipeline == GRADING)
        .order_by(Grading.attempt)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    held = list(attempts)
    return next(attempt for attempt in held if attempt.id == grading), held


def cancel_refusal(row: Grading, attempts: Sequence[Grading]) -> UniconError | None:
    status = row.status
    if status is not GradingStatus.SYSTEM_ERROR:
        return WrongStatus(
            "Only a grading that failed with a system error can be cancelled, and this one "
            f"{STATUS_WORDS[status]}.",
            current=status.value,
        )
    if _later(row, attempts):
        return Conflict("This submission has a later attempt. Cancel that one instead.")
    return None


def retry_refusal(row: Grading, attempts: Sequence[Grading]) -> UniconError | None:
    status = row.status
    if status not in FINISHED:
        return WrongStatus(
            f"This grading {STATUS_WORDS[status]} and has not finished, so it cannot be "
            "retried yet.",
            current=status.value,
        )
    if cancelled_by_manager(row):
        return WrongStatus(
            "The organisers cancelled this submission, which ends it, so it is not graded again.",
            current=status.value,
        )
    if _later(row, attempts):
        return Conflict("This submission has a later attempt. Retry that one instead.")
    if any(unfinished(other) for other in attempts):
        return Conflict(
            "Another attempt of this submission is still being graded. Wait for it to finish."
        )
    return None


def score_again_refusal(
    row: Grading, attempts: Sequence[Grading], *, scored: bool
) -> UniconError | None:
    status = row.status
    if status is not GradingStatus.DONE:
        return WrongStatus(
            f"Only a done grading can be scored again, and this one {STATUS_WORDS[status]}.",
            current=status.value,
        )
    if _later(row, attempts):
        return Conflict("This submission has a later attempt. Score that one instead.")
    if not scored:
        return Conflict("This grading has no scoring to run again.")
    return None


def _later(row: Grading, attempts: Sequence[Grading]) -> bool:
    return any(other.attempt > row.attempt for other in attempts)


@action
async def cancel(
    ctx: Context, organiser: Organiser, grading: uuid.UUID, reason: str
) -> GradingRecord:
    """End a submission whose latest grading reads as a system error, with
    `reason`, a sentence its contestant reads. One with an earlier result
    keeps counting as that result; one without is void.
    """
    sentence = cancel_reason(reason)
    row, attempts = await _held(ctx, organiser, grading)
    refuse(cancel_refusal(row, attempts))
    finish(ctx, row, GradingStatus.CANCELLED, error=row.error)
    row.cancel_reason = sentence
    await ctx.db.flush()
    log.info("gradings.cancelled", grading=str(row.id), user_id=organiser.user.id)
    good = previous_with_result(attempts, row)
    return record(row, latest=True, last_good=good.attempt if good else None)


@action
async def retry(ctx: Context, organiser: Organiser, grading: uuid.UUID) -> GradingRecord:
    """A new attempt of a submission's latest grading once it is finished.
    Without room under `submissions.max` the new attempt ends `over_limit` at
    once, as the grading's `retry_limit` said it would.
    """
    row, attempts = await _held(ctx, organiser, grading)
    refuse(retry_refusal(row, attempts))
    over = await over_limit(ctx, row)
    made = await next_attempt(ctx, row, row.publication_id, over_limit=over)
    await ctx.db.flush()
    log.info(
        "gradings.retried", grading=str(row.id), attempt=made.attempt, over_limit=over is not None
    )
    good = latest_with_result(attempts)
    return record(made, latest=True, last_good=good.attempt if good else None)


@action
async def score_again(ctx: Context, organiser: Organiser, grading: uuid.UUID) -> GradingRecord:
    """Run a submission's scoring again, its grading kept, at the
    publication its last score row scored against.
    """
    row, attempts = await _held(ctx, organiser, grading)
    last = await ctx.db.scalar(
        select(Grading)
        .where(Grading.pipeline == SCORE, Grading.scored_id == row.id, OWN_SCORING)
        .order_by(Grading.attempt.desc())
        .limit(1)
    )
    refuse(score_again_refusal(row, attempts, scored=last is not None))
    assert last is not None
    made = await queue_score(ctx, row, last.publication_id)
    await ctx.db.flush()
    log.info("gradings.scored_again", grading=str(row.id), attempt=made.attempt)
    return record(row, latest=True, scored=True)


@action
async def rejudge(ctx: Context, organiser: Organiser, task: TaskId) -> Rejudged:
    """The task is held, as a save holds it, so a save's regrade and this
    one each start from every attempt the other made.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    await locks.hold_task(ctx, task)
    current = await contestant_view.task(ctx, task)
    if current is None:
        raise NotFound(
            "The task has no publication to grade against yet. Save it so that it publishes."
        )
    return await regrade(
        ctx,
        task,
        current.publication.id,
        cause=RegradeCause.REJUDGE,
        by=organiser.user.id,
        limit=current.definition.submissions.max,
    )

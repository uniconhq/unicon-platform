"""The one place a grading's pipeline is started. The row stays locked from
before Forgejo is asked until the pipeline's id is kept, so of two starts at
once the second waits, and finds it started. A process that dies in between
leaves the row `queued`: the sweep starts it again, and Forgejo cancels the
pipeline of the first start, as both are one grading's.
"""

import uuid

from sqlalchemy import select

from unicon.db.tables import Grading
from unicon.domain.errors import (
    Forbidden,
    Misconfigured,
    NotFound,
    PortError,
    Rejected,
    Unavailable,
)
from unicon.domain.grading import QUEUED_LIMIT, GradingStatus
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services.grading.concluding import Ending
from unicon.services.grading.ending import end
from unicon.services.grading.preparing import Ready, prepare
from unicon.services.grading.records import (
    NO_ANSWER,
    NO_ANSWER_IN_A_DAY,
    NO_RUN,
    PUBLICATION_GONE,
    REFUSED,
)
from unicon.services.grading.rows import changed, find
from unicon.services.turns import Turns

log = get_logger(__name__)

STARTS_AT_ONCE = 8
"""Each holds a connection for the second Forgejo takes to answer, and the
pool is everyone's."""

_room = Turns(STARTS_AT_ONCE)


async def start(ctx: Context, grading: uuid.UUID) -> None:
    """Start the pipeline of a grading still `queued`, on a unit of work of
    its own. One Forgejo does not answer for stays queued for the sweep; one
    refused ends.
    """
    async with _room():
        row = await find(ctx, grading)
        if row is None or row.status != GradingStatus.QUEUED:
            return
        await ctx.let_go()
        try:
            ready = await prepare(ctx, row)
            await ctx.let_go()
            if isinstance(ready, Ready):
                await _dispatch(ctx, grading, ready)
                return
            ending = ready
        except Unavailable as exc:
            await _unanswered(ctx, grading, exc)
            return
        except PortError as exc:
            _log_failure(grading, exc)
            ending = Ending(_refusal(exc))
        # Lets go of the row, which `end` locks after the task and never before.
        await ctx.db.commit()
        await end(ctx, grading, ending, pipeline=None)


async def _dispatch(ctx: Context, grading: uuid.UUID, ready: Ready) -> None:
    row = await _queued(ctx, grading)
    if row is None:
        return
    row.pipeline_id = await ctx.adapters.grading.start(ready.dispatch, ready.given)
    row.status = GradingStatus.DISPATCHED
    row.dispatched_at = ctx.now
    row.error = row.start_failing_since = None
    changed(ctx, row)
    log.info("gradings.dispatched", grading=str(grading), pipeline=row.pipeline_id)


async def _queued(ctx: Context, grading: uuid.UUID) -> Grading | None:
    """The row locked, once whoever holds it lets go; none when it moved on."""
    return (
        await ctx.db.scalars(
            select(Grading)
            .where(Grading.id == grading, Grading.status == GradingStatus.QUEUED)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one_or_none()


async def _unanswered(ctx: Context, grading: uuid.UUID, exc: Unavailable) -> None:
    """The row says why it waits, for `QUEUED_LIMIT` at most since Forgejo
    first did not answer; then it ends, for a manager to retry."""
    _log_failure(grading, exc)
    await ctx.db.commit()
    row = await _queued(ctx, grading)
    if row is None:
        return
    if row.start_failing_since is None:
        row.start_failing_since = ctx.now
        row.error = NO_ANSWER
        changed(ctx, row)
    if ctx.now < row.start_failing_since + QUEUED_LIMIT:
        return
    await ctx.db.commit()
    await end(ctx, grading, Ending(NO_ANSWER_IN_A_DAY, retried=False), pipeline=None)


def _log_failure(grading: uuid.UUID, exc: PortError) -> None:
    log.warning(
        "gradings.start_failed", grading=str(grading), error=type(exc).__name__, detail=exc.detail
    )


def _refusal(exc: PortError) -> str:
    match exc:
        case Forbidden():
            return REFUSED
        case Misconfigured() | Rejected():
            return NO_RUN
        case NotFound():
            return PUBLICATION_GONE
        case _:
            return NO_ANSWER

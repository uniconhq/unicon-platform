"""A grading's pipeline looked at: Forgejo is asked where it is, and once it
is over its artifacts are read and the grading ends. Forgejo's event and the
sweep both come here, so it makes no difference which of them comes first.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from unicon.db.tables import Grading
from unicon.domain.errors import Forbidden, Misconfigured, NotFound, PortError, Unavailable
from unicon.domain.grading import (
    GONE,
    NEVER_BEGAN,
    GradingStatus,
    PipelineEnded,
)
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services.grading.concluding import UNREAD, Ending, conclude
from unicon.services.grading.ending import end
from unicon.services.grading.read_artifacts import STORE_REFUSED, StoreRefused, read
from unicon.services.grading.records import REFUSED, UNREAD_OUTPUTS, UNREAD_PIPELINE
from unicon.services.grading.rows import changed, find
from unicon.services.turns import Turns

log = get_logger(__name__)

STARTED = (GradingStatus.DISPATCHED, GradingStatus.RUNNING)
LOOKS_AT_ONCE = 8
"""A pipeline's artifacts are up to gigabytes, read to this process's disk."""

_room = Turns(LOOKS_AT_ONCE)
_reading: set[uuid.UUID] = set()
"""The gradings whose artifacts this process reads now, so the event and the
sweep never download one pipeline's twice at once."""


async def look(ctx: Context, grading: uuid.UUID) -> None:
    """On a unit of work of its own, which holds no connection while Forgejo
    and the store answer. While either does not, the row waits."""
    async with _room():
        row = await find(ctx, grading)
        if row is None or row.status not in STARTED or row.result is not None:
            return
        assert row.pipeline_id is not None
        pipeline = row.pipeline_id
        await ctx.let_go()
        try:
            state = await ctx.adapters.grading.pipeline_state(row.task_id, pipeline)
            if state.started is not None and row.status == GradingStatus.DISPATCHED:
                await _begun(ctx, grading, state.started)
            if not state.ended() or grading in _reading:
                return
            ending = await _read(ctx, row) if state.started is not None else Ending(NEVER_BEGAN)
        except Unavailable as exc:
            log.warning("gradings.unanswered", grading=str(grading), error=type(exc).__name__)
            return
        except PortError as exc:
            log.warning("gradings.refused", grading=str(grading), error=type(exc).__name__)
            ending = Ending(_refusal(exc))
        await end(ctx, grading, ending, pipeline=pipeline)


async def pipeline_ended(ctx: Context, ended: PipelineEnded) -> None:
    """Look at the grading whose pipeline Forgejo says is over; none for one
    already ended, or stopped."""
    grading = await ctx.db.scalar(
        select(Grading.id).where(
            Grading.task_id == ended.task,
            Grading.pipeline_id == ended.pipeline,
            Grading.status.in_(STARTED),
        )
    )
    if grading is not None:
        await ctx.let_go()
        await look(ctx, grading)


async def _begun(ctx: Context, grading: uuid.UUID, at: datetime) -> None:
    """A machine took the pipeline since the last look. Committed at once, so
    the row is let go of while the artifacts are read."""
    row = await find(ctx, grading, lock=True)
    if row is not None and row.status == GradingStatus.DISPATCHED:
        row.status = GradingStatus.RUNNING
        row.started_at = at
        changed(ctx, row)
    await ctx.db.commit()


async def _read(ctx: Context, row: Grading) -> Ending:
    _reading.add(row.id)
    try:
        return await conclude(ctx, row, await read(ctx, row))
    except Misconfigured as exc:
        log.warning("gradings.unread", grading=str(row.id), error=exc.detail)
        return Ending(UNREAD)
    except StoreRefused as exc:
        log.warning("gradings.store_refused", grading=str(row.id), error=str(exc))
        return Ending(STORE_REFUSED)
    except PortError, SQLAlchemyError:
        raise
    except Exception:
        # It would fail the same way at every look, for good.
        log.exception("gradings.unreadable", grading=str(row.id))
        return Ending(UNREAD_OUTPUTS)
    finally:
        _reading.discard(row.id)


def _refusal(exc: PortError) -> str:
    match exc:
        case Forbidden():
            return REFUSED
        case NotFound():
            return GONE
        case _:
            return UNREAD_PIPELINE

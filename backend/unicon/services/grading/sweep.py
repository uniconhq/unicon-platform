"""The sweep, once a minute: what the start after a commit and Forgejo's
events missed. It starts the gradings still queued, looks at the pipeline of
each that is started, and deletes the tokens of those that have ended.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta

from sqlalchemy import select

from unicon.db.tables import Grading
from unicon.domain.errors import PortError
from unicon.domain.grading import START_WAIT, UNFINISHED, GradingStatus
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import ActionSetup, Context
from unicon.runtime.held import setup_or_held
from unicon.services.grading.looking import STARTED, look
from unicon.services.grading.starting import start

log = get_logger(__name__)

SWEEP_EVERY = timedelta(minutes=1)
STARTS_A_PASS = 50
"""How many queued gradings one pass starts; the rest wait for the next pass,
so a pass after many starts were lost still looks at the started ones soon."""


async def sweeping() -> None:
    while True:
        try:
            await sweep()
        except Exception:
            log.exception("gradings.sweep_failed")
        await asyncio.sleep(SWEEP_EVERY.total_seconds())


async def sweep(setup: ActionSetup | None = None) -> None:
    setup = setup_or_held(setup)
    await _each(setup, await _waiting(setup), start)
    await _each(setup, await _started(setup), look)
    await _drop_tokens(setup)


async def _each(
    setup: ActionSetup,
    gradings: Sequence[uuid.UUID],
    work: Callable[[Context, uuid.UUID], Awaitable[None]],
) -> None:
    """Each on a unit of work of its own, so one that fails undoes and stops
    only itself."""

    async def one(grading: uuid.UUID) -> None:
        try:
            async with setup.unit_of_work() as ctx:
                await work(ctx, grading)
        except Exception:
            log.exception("gradings.sweep_row_failed", grading=str(grading))

    await asyncio.gather(*(one(grading) for grading in gradings))


@action
async def _waiting(ctx: Context) -> Sequence[uuid.UUID]:
    """Those whose start was lost, or that Forgejo did not answer for."""
    found = await ctx.db.scalars(
        select(Grading.id)
        .where(
            Grading.status == GradingStatus.QUEUED,
            Grading.queued_at <= ctx.now - START_WAIT,
        )
        # So those that fail every time never keep the others from their turn.
        .order_by(Grading.start_failing_since.asc().nulls_first(), Grading.queued_at)
        .limit(STARTS_A_PASS)
    )
    return found.all()


@action
async def _started(ctx: Context) -> Sequence[uuid.UUID]:
    found = await ctx.db.scalars(
        select(Grading.id)
        .where(Grading.status.in_(STARTED), Grading.result.is_(None))
        .order_by(Grading.queued_at)
    )
    return found.all()


@action
async def _drop_tokens(ctx: Context) -> None:
    """Those its grading's end did not delete."""
    try:
        holders = await ctx.adapters.grading.token_holders()
    except PortError as exc:
        log.warning("gradings.tokens_unread", error=type(exc).__name__)
        return
    live = set(
        await ctx.db.scalars(
            select(Grading.id).where(Grading.id.in_(holders), Grading.status.in_(UNFINISHED))
        )
    )
    await ctx.let_go()
    for grading in holders:
        if grading in live:
            continue
        try:
            await ctx.adapters.grading.drop_token(grading)
        except PortError as exc:
            log.warning("gradings.token_kept", grading=str(grading), error=type(exc).__name__)
            return
        log.info("gradings.token_dropped", grading=str(grading))

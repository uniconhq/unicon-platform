"""Live updates: the stream a signed-in session reads nudges from, and what
it may hear.

The audience is read again every `AUDIENCE_KEPT`, so a role taken away
reaches the stream within minutes, and at once for someone let in to a
contest, who is told to `resync`. Nothing a stream
sends carries anything a person could read: a nudge is a kind and an id.
"""

import asyncio
import time
import uuid
from collections.abc import AsyncGenerator

from unicon.domain.errors import Forbidden, SessionExpired, Unauthenticated, Unavailable
from unicon.domain.identity import AsUser
from unicon.domain.live import Audience, Nudge, NudgeKind
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import ActionSetup, Context
from unicon.runtime.held import setup_or_held
from unicon.services import contestants, identity, sessions

log = get_logger(__name__)

HEARTBEAT = 15.0
RECHECK = 60.0
AUDIENCE_KEPT = 300.0


@action
async def audience(ctx: Context, session: Session, previous: Audience | None = None) -> Audience:
    """The roles are read at the git host with the person's own credential once
    the connection is let go of. A git host that does not answer, or a
    credential that has expired while only the stream was open, leaves the
    roles `previous` held, or none.
    """
    contests = await contestants.approved_contests(ctx, session.user_id)
    mine = await contestants.contestant_ids(ctx, session.user_id)
    grants = previous.grants if previous is not None else ()
    try:
        credential = await sessions.credential_for(ctx, session.id)
    except Unavailable:
        return Audience(user_id=session.user_id, grants=grants, contests=contests, contestants=mine)
    await ctx.let_go()
    try:
        grants = tuple(await ctx.adapters.orgs.roles_of(AsUser(session.user_id, credential)))
    except Unavailable:
        pass
    except Forbidden:
        sessions.revoke_at_end(ctx, session.id)
        raise SessionExpired("Your session has ended. Sign in again.") from None
    return Audience(
        user_id=session.user_id, grants=tuple(grants), contests=contests, contestants=mine
    )


async def stream(
    session_id: uuid.UUID,
    *,
    setup: ActionSetup | None = None,
    heartbeat: float = HEARTBEAT,
    recheck: float = RECHECK,
    refresh: float = AUDIENCE_KEPT,
) -> AsyncGenerator[Nudge | None]:
    """The nudges the session hears, and `None` whenever `heartbeat` seconds
    pass without one. The first item is a `None` as soon as it has
    subscribed, so a host that waits for it has every refusal raised
    before it answers. It holds no connection while it waits, and checks the
    session again every `RECHECK` without counting that as the person being
    there; a session that ends while the stream is open ends it quietly.
    """
    on = setup_or_held(setup)
    session = await identity.current(session_id, setup=on)
    async with on.broker.subscription(
        await audience(on, session), session=session_id
    ) as subscription:
        yield None
        checked = refreshed = time.monotonic()
        while True:
            try:
                nudge: Nudge | None = await _next(subscription.queue, heartbeat)
            except TimeoutError:
                nudge = None
            if subscription.ended:
                log.info("live.replaced", session=str(session_id))
                return
            now = time.monotonic()
            try:
                if now - checked >= recheck:
                    checked = now
                    session = await _still_on(on, session_id)
                let_in = nudge is not None and nudge.kind is NudgeKind.RESYNC and nudge.user
                if let_in or now - refreshed >= refresh:
                    refreshed = now
                    subscription.audience = await audience(on, session, subscription.audience)
            except Unauthenticated, SessionExpired:
                log.info("live.session_ended", session=str(session_id))
                return
            yield nudge


@action
async def _still_on(ctx: Context, session_id: uuid.UUID) -> Session:
    session, _ = await sessions.check(ctx, session_id, touch=False)
    return session


async def _next(queue: asyncio.Queue[Nudge], within: float) -> Nudge:
    async with asyncio.timeout(within):
        return await queue.get()

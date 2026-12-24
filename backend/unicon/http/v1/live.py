"""One Server-Sent Events stream per open tab of a signed-in session,
carrying the nudges the session may hear. A page that hears one
asks for the thing again through the ordinary routes, so a stream left open
in a tab is never a second way to read anything.

FastAPI writes a comment whenever fifteen seconds pass with nothing to say,
which keeps proxies from closing the stream, and the headers that ask nginx
not to buffer it.
"""

from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent

from unicon.domain import live as live_domain
from unicon.http.deps import CurrentSession
from unicon.services import live as live_service

RETRY_MS = 5000

router = APIRouter(tags=["live"])


async def subscribed(
    session: CurrentSession,
) -> AsyncIterator[AsyncIterator[live_domain.Nudge | None]]:
    """The session's stream once the service has checked the session and
    subscribed. It is waited for here, before the answer starts, so a refusal
    is an ordinary error answer and never a 200 that ends at once.
    """
    async with aclosing(live_service.stream(session.id)) as nudges:
        await anext(nudges)
        yield nudges


@router.get(
    "/live",
    operation_id="streamLiveUpdates",
    summary="The nudges the caller's session may hear, as Server-Sent Events",
    response_class=EventSourceResponse,
)
async def stream_live_updates(
    nudges: Annotated[AsyncIterator[live_domain.Nudge | None], Depends(subscribed)],
) -> AsyncIterator[ServerSentEvent]:
    """Each event is named by its kind and carries one id."""
    yield ServerSentEvent(retry=RETRY_MS)
    async for nudge in nudges:
        if nudge is not None:
            yield ServerSentEvent(event=nudge.kind.value, raw_data=nudge.id)

"""The door the events hook pushes Forgejo's events through. Forgejo calls it
with no session and no browser, so the signature over the body is what admits
a request, checked before anything in it is read. An event let in is answered
204 at once and only then handed on, so Forgejo never waits on that work; a
failure then is only logged, and never the body, which can hold a token. What
the event would have brought comes all the same: a page at its next poll, a
grading's end by the sweep.
"""

from fastapi import APIRouter, Request, Response, status
from starlette.background import BackgroundTask

from unicon.api import events
from unicon.api.log import get_logger
from unicon.http import raw

log = get_logger(__name__)

NO_CONTENT = status.HTTP_204_NO_CONTENT
MAX_BODY = 1024 * 1024

router = APIRouter(tags=["events"])


@router.post(
    events.EVENTS_PATH,
    operation_id="receiveForgejoEvent",
    summary="An event Forgejo pushes",
    status_code=NO_CONTENT,
)
async def receive_forgejo_event(request: Request) -> Response:
    """The signature is the hex HMAC-SHA256 of the raw body under the event
    secret, in the first of Unicon's signature headers the request carries,
    `X-Forgejo-Signature` and then `X-Gitea-Signature`; the event's kind is
    in `X-Forgejo-Event` or `X-Gitea-Event`.
    """
    body = await raw.body(request, MAX_BODY, "An event's body")
    signature = _first(request, events.SIGNATURE_HEADERS)
    await events.check(body, signature)
    kind = _first(request, events.KIND_HEADERS)
    return Response(status_code=NO_CONTENT, background=BackgroundTask(_publish, kind, body))


async def _publish(kind: str, body: bytes) -> None:
    try:
        await events.publish(kind, body)
    except Exception:
        log.exception("events.publish_failed", kind=kind)


def _first(request: Request, names: tuple[str, ...]) -> str:
    return next((request.headers[name] for name in names if name in request.headers), "")

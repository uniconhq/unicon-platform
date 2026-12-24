"""Events Forgejo pushes to the platform: the events hook sends every
repository's issue events and the end of every pipeline, signed with the hex
HMAC-SHA256 of the raw body. The route answers as soon as `check` passes, so
Forgejo never waits on the work behind it, then hands the body to `publish`.

An event is a hint to go and look: what it names is read from Forgejo. A
pipeline's body holds the token its submission is read with, so no body is
ever logged.
"""

import hashlib
import hmac

from unicon.domain.errors import Forbidden
from unicon.domain.live import Nudge, NudgeKind
from unicon.domain.roles import contest_scope, task_scope
from unicon.domain.threads import ThreadChange, ThreadKind
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import grading, release

log = get_logger(__name__)

EVENTS_PATH = "/api/v1/events/forgejo"
"""Where the platform takes Forgejo's events, under its internal URL."""
SIGNATURE_HEADERS = ("X-Forgejo-Signature", "X-Gitea-Signature")
KIND_HEADERS = ("X-Forgejo-Event", "X-Gitea-Event")


@action
async def check(ctx: Context, body: bytes, signature: str) -> None:
    """Compared as bytes in constant time, so a signature holding characters
    no digest has is refused as wrong, like any other.
    """
    secret = ctx.settings.event_secret.get_secret_value().encode()
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest().encode()
    if not hmac.compare_digest(expected, signature.strip().lower().encode()):
        log.info("events.refused", reason="signature")
        raise Forbidden("The event's signature does not match.")


@action
async def publish(ctx: Context, kind: str, body: bytes) -> None:
    """Anything it cannot read is passed over: the push was answered
    already, and there is nobody to tell.
    """
    ended = ctx.adapters.grading.read_event(kind, body)
    if ended is not None:
        await grading.pipeline_ended(ctx, ended)
        return
    change = ctx.adapters.threads.read_event(kind, body)
    if change is None:
        return
    nudge = await _nudge(ctx, change)
    if nudge is not None:
        ctx.nudge(nudge)


async def _nudge(ctx: Context, change: ThreadChange) -> Nudge | None:
    if change.kind is ThreadKind.QUESTION:
        asker = change.asker
        return Nudge(
            NudgeKind.QUESTION,
            change.thread,
            contestant=str(asker.contestant_id) if asker is not None else None,
            scope=contest_scope(change.contest),
        )
    if change.task is None:
        return Nudge(
            NudgeKind.ANNOUNCEMENT,
            change.thread,
            scope=contest_scope(change.contest),
            contest=change.contest,
        )
    shown = await release.task_shown(ctx, change.contest, change.task)
    return Nudge(
        NudgeKind.ANNOUNCEMENT,
        change.thread,
        scope=task_scope(change.task),
        contest=change.contest if shown else None,
    )

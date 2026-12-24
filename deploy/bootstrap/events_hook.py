"""The events hook: one system hook that sends every repository's issue
events, and the end of every pipeline, to the backend. Without
`is_system_webhook` the same call makes a default hook, which Forgejo copies
into every new repository.

Forgejo shows a hook without its secret, so .env.generated keeps a fingerprint of the
secret and the events the hook was made with, written only once Forgejo has
the hook. A run that finds no fingerprint, or another one, makes the hook
again: so a secret that changed there, by hand or in a run that stopped
before it reached Forgejo, always reaches it, and so do events added here.
"""

from __future__ import annotations

import hashlib
from typing import Any

from bootstrap.forgejo import Forgejo, ForgejoError

HOOKS_PATH = "/admin/hooks"
# The path must match Unicon's EVENTS_PATH; the e2e test of the hook checks it.
EVENTS_URL = "http://backend:8000/api/v1/events/forgejo"
EVENTS = [
    "issues",
    "issue_comment",
    # A pipeline's end has four events, one for each way it can end.
    "workflow_run_success",
    "workflow_run_failure",
    "workflow_run_cancelled",
    "workflow_run_skipped",
]
MADE_FOR = "UNICON_EVENT_HOOK_FOR"


def fingerprint(secret: str) -> str:
    """Enough to tell two secrets apart, or a hook for fewer events, and
    nothing that helps find a secret."""
    return hashlib.sha256("\n".join([secret, *EVENTS]).encode()).hexdigest()[:16]


def ensure(forgejo: Forgejo, token: str, secret: str, *, made_for: str) -> bool:
    """Whether this run made the hook. `made_for` is the fingerprint
    .env.generated holds of what the hook was last made with."""
    found = [
        hook
        for hook in _answer(forgejo.api("GET", HOOKS_PATH, token=token))
        if (hook.get("config") or {}).get("url") == EVENTS_URL
    ]
    if len(found) == 1 and made_for == fingerprint(secret):
        return False
    for hook in found:
        _answer(forgejo.api("DELETE", f"{HOOKS_PATH}/{hook['id']}", token=token))
    _answer(
        forgejo.api(
            "POST",
            HOOKS_PATH,
            token=token,
            body={
                "type": "forgejo",
                "active": True,
                "events": EVENTS,
                "config": {
                    "url": EVENTS_URL,
                    "content_type": "json",
                    "secret": secret,
                    "is_system_webhook": "true",
                },
            },
        )
    )
    return True


def _answer(answer: tuple[int, Any]) -> Any:
    status, body = answer
    if status >= 400:
        raise ForgejoError(f"the events hook: Forgejo answered {status}")
    return body

"""An event Forgejo pushes passes when its signature is the site's event
secret over the raw body, and is refused, the same way each time, otherwise.
"""

import hashlib
import hmac
import json
import logging

import pytest

from unicon.adapters.ids import pipeline_ended
from unicon.domain.errors import Forbidden
from unicon.domain.grading import PipelineEnded
from unicon.domain.ids import PipelineId, TaskId
from unicon.runtime.context import Context
from unicon.services import events
from unicon.testing import logged

BODY = b'{"action": "push", "repository": {"name": "spring.contest"}}'


def _signed(secret: bytes, body: bytes = BODY) -> str:
    return hmac.new(secret, body, hashlib.sha256).hexdigest()


async def test_a_signed_event_passes_and_a_bad_one_is_refused(
    ctx: Context, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    good = _signed(ctx.settings.event_secret.get_secret_value().encode())

    await events.check(ctx, BODY, good)
    await events.check(ctx, BODY, f" {good.upper()}\n")

    with pytest.raises(Forbidden):
        await events.check(ctx, BODY, "0" * 64)
    with pytest.raises(Forbidden):
        await events.check(ctx, BODY + b" ", good)
    with pytest.raises(Forbidden):
        await events.check(ctx, BODY, "")
    with pytest.raises(Forbidden):
        await events.check(ctx, BODY, _signed(b"another secret"))
    assert len(logged(caplog, "events.refused")) == 4


async def test_a_signature_that_is_not_plain_text_is_refused_like_any_wrong_one(
    ctx: Context,
) -> None:
    with pytest.raises(Forbidden):
        await events.check(ctx, BODY, "é" * 64)


def test_the_door_is_where_the_sites_hook_pushes_to() -> None:
    assert events.EVENTS_PATH == "/api/v1/events/forgejo"
    assert events.SIGNATURE_HEADERS[0] == "X-Forgejo-Signature"


TOKEN = "f00dfeedf00dfeedf00dfeedf00dfeedf00dfeed"


def _ended(repository: object = None, pipeline: object = 17) -> dict[str, object]:
    """The end of a pipeline as Forgejo pushes it, its inputs with the token
    the submission is read with inside."""
    return {
        "action": "success",
        "run": {
            "id": pipeline,
            "repository": repository or {"name": "spring.sum.task", "owner": {"login": "acme"}},
            "event_payload": json.dumps({"inputs": {"run": {"submission_token": TOKEN}}}),
        },
    }


@pytest.mark.parametrize("status", ["success", "failure", "cancelled", "skipped"])
def test_the_end_of_a_tasks_pipeline_is_read(status: str) -> None:
    body = json.dumps(_ended()).encode()

    assert pipeline_ended(f"workflow_run_{status}", body) == PipelineEnded(
        TaskId("acme/spring/sum"), PipelineId("17")
    )


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("workflow_run", _ended()),
        ("workflow_run_requested", _ended()),
        ("issues", _ended()),
        ("workflow_run_success", _ended({"name": "spring.contest", "owner": {"login": "acme"}})),
        ("workflow_run_success", _ended({"name": "someones-own", "owner": {"login": "bob"}})),
        ("workflow_run_success", _ended({"name": "spring.sum.task"})),
        ("workflow_run_success", _ended(pipeline="../../../admin")),
        ("workflow_run_success", _ended(pipeline=None)),
        ("workflow_run_success", {"run": TOKEN}),
        ("workflow_run_success", [TOKEN]),
    ],
)
def test_any_other_event_names_no_pipeline(kind: str, body: object) -> None:
    assert pipeline_ended(kind, json.dumps(body).encode()) is None


async def test_the_token_in_an_event_is_never_logged(
    ctx: Context, caplog: pytest.LogCaptureFixture
) -> None:
    """Neither when the event is refused nor when it does not read, or names
    a pipeline no grading has."""
    caplog.set_level(logging.DEBUG)
    whole = json.dumps(_ended()).encode()

    with pytest.raises(Forbidden):
        await events.check(ctx, whole, _signed(b"another secret", whole))
    for body in (whole, whole[:-1], json.dumps({"run": TOKEN}).encode(), b"\xff" + whole):
        await events.publish(ctx, "workflow_run_success", body)

    assert TOKEN not in caplog.text

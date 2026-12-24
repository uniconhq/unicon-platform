"""Announcements and questions over HTTP, Forgejo's push telling the
streams what it changed, and the stream itself, which writes each nudge as an
event named by its kind with the id as its data.
"""

import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, Mock

import httpx
import psycopg
import pytest

from tests.http.integration.conftest import CONTEST, ORIGIN, TASK, contestant_of, enter, sign_in_as
from unicon.api import events as unicon_events
from unicon.api import live as unicon_live
from unicon.api.errors import Unavailable
from unicon.api.events import EVENTS_PATH
from unicon.api.live import Nudge, NudgeKind
from unicon.testing import FakeAdapters, Setup

KEY = "one-press-of-the-button"
NOTE = {"title": "Welcome", "body": "Good luck.", "idempotency_key": KEY}


async def test_an_organiser_announces_and_a_contestant_reads_the_open_ones(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)
    on_contest = await client.post(f"{CONTEST}/announcements", json=NOTE, headers=ORIGIN)
    again = await client.post(f"{CONTEST}/announcements", json=NOTE, headers=ORIGIN)
    on_task = await client.post(
        f"{TASK}/announcements",
        json={"title": "On sum", "body": "Read n first.", "idempotency_key": "press-sum"},
        headers=ORIGIN,
    )
    old = await client.post(
        f"{CONTEST}/announcements",
        json={"title": "Old", "body": "o", "idempotency_key": "press-old"},
        headers=ORIGIN,
    )
    edit = f"{CONTEST}/announcements/{on_contest.json()['number']}"
    seen = {"title": NOTE["title"], "body": NOTE["body"]}
    edited = await client.patch(
        edit,
        json={"title": "Welcome all", "body": "Good luck, all.", "seen": seen},
        headers=ORIGIN,
    )
    stale = await client.patch(
        edit, json={"title": "Welcome", "body": "Bring a pen.", "seen": seen}, headers=ORIGIN
    )
    closed = await client.post(
        f"{CONTEST}/announcements/{old.json()['number']}/close", headers=ORIGIN
    )
    managed = await client.get(f"{CONTEST}/announcements")
    empty = await client.post(
        f"{CONTEST}/announcements",
        json={"title": " ", "body": "b", "idempotency_key": "press-empty"},
        headers=ORIGIN,
    )
    await sign_in_as(client, entered, 20)
    home = await client.get(f"{CONTEST}/home/announcements")
    page = await client.get(f"{TASK}/page/announcements")

    assert on_contest.status_code == 201, on_contest.text
    assert (again.status_code, again.json()) == (201, on_contest.json())
    assert on_task.status_code == 201, on_task.text
    assert edited.json()["title"] == "Welcome all"
    assert (stale.status_code, stale.json()["code"]) == (409, "announcement_changed")
    assert stale.json()["now"] == {"title": "Welcome all", "body": "Good luck, all."}
    assert closed.json()["closed"] is True
    assert [(note["title"], note["closed"]) for note in managed.json()] == [
        ("Welcome all", False),
        ("Old", True),
    ]
    assert (empty.status_code, empty.json()["code"], empty.json()["field"]) == (
        422,
        "invalid_message",
        "title",
    )
    assert [(note["title"], note["where"]["task"]) for note in home.json()] == [
        ("Welcome all", None),
        ("On sum", "sum"),
    ]
    assert [note["title"] for note in page.json()] == ["On sum"]


@pytest.mark.parametrize("place", [CONTEST, TASK], ids=["contest", "task"])
async def test_an_organiser_reopens_a_closed_announcement_and_contestants_see_it_again(
    client: httpx.AsyncClient, entered: FakeAdapters, place: str
) -> None:
    await sign_in_as(client, entered, 7)
    posted = await client.post(f"{place}/announcements", json=NOTE, headers=ORIGIN)
    number = posted.json()["number"]
    await client.post(f"{place}/announcements/{number}/close", headers=ORIGIN)
    await sign_in_as(client, entered, 20)
    hidden = await client.get(f"{CONTEST}/home/announcements")
    refused = await client.post(f"{place}/announcements/{number}/reopen", headers=ORIGIN)
    await sign_in_as(client, entered, 7)

    reopened = await client.post(f"{place}/announcements/{number}/reopen", headers=ORIGIN)
    again = await client.post(f"{place}/announcements/{number}/reopen", headers=ORIGIN)
    missing = await client.post(f"{place}/announcements/{number + 1}/reopen", headers=ORIGIN)
    await sign_in_as(client, entered, 20)
    shown = await client.get(f"{CONTEST}/home/announcements")

    assert hidden.json() == []
    assert refused.status_code == 403
    assert reopened.status_code == 200, reopened.text
    assert (reopened.json()["title"], reopened.json()["closed"]) == ("Welcome", False)
    assert again.json() == reopened.json()
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert [(note["title"], note["closed"]) for note in shown.json()] == [("Welcome", False)]
    assert len(entered.calls_to("reopen_thread")) == 1


async def test_a_question_is_asked_answered_followed_up_and_answered_publicly(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    desk = "contestant" + (await contestant_of(client)).replace("-", "")
    asked = await client.post(
        f"{CONTEST}/questions",
        json={
            "title": "Input size?",
            "body": "How big is n?",
            "task": "sum",
            "idempotency_key": KEY,
        },
        headers=ORIGIN,
    )
    number = asked.json()["number"]
    question = f"{CONTEST}/organise/questions/{desk}/{number}"
    await sign_in_as(client, entered, 7)
    inbox = await client.get("/api/v1/orgs/acme/questions")
    replied = await client.post(
        f"{question}/replies", json={"body": "Up to 10^5.", "idempotency_key": KEY}, headers=ORIGIN
    )
    marked = await client.put(f"{question}/answered", headers=ORIGIN)
    answered_inbox = await client.get("/api/v1/orgs/acme/questions")
    everything = await client.get(f"{CONTEST}/organise/questions")
    unmarked = await client.delete(f"{question}/answered", headers=ORIGIN)
    await client.put(f"{question}/answered", headers=ORIGIN)
    public = await client.post(
        f"{question}/announcement", json={"title": "On n", "body": "At most 10^5."}, headers=ORIGIN
    )
    await sign_in_as(client, entered, 20)
    followed = await client.post(
        f"{CONTEST}/questions/{number}/comments",
        json={"body": "And m?", "idempotency_key": KEY},
        headers=ORIGIN,
    )
    mine = await client.get(f"{CONTEST}/questions")
    page = await client.get(f"{TASK}/page/announcements")

    assert asked.status_code == 201, asked.text
    assert (asked.json()["task"], asked.json()["asker"]) == ("sum", desk)
    assert [entry["number"] for entry in inbox.json()] == [number]
    assert (replied.json()["answered"], replied.json()["closed"]) == (False, False)
    assert (marked.json()["answered"], marked.json()["closed"]) == (True, True)
    assert answered_inbox.json() == []
    assert [entry["answered"] for entry in everything.json()] == [True]
    assert unmarked.json()["answered"] is False
    assert public.status_code == 201, public.text
    posted = public.json()["announcement"]
    assert posted["answers"] == {"asker": desk, "number": number}
    # A public answer marks the question answered and leaves a message on
    # it naming the announcement, by its task and number.
    question_now = public.json()["question"]
    assert (question_now["answered"], question_now["closed"]) == (True, True)
    assert question_now["messages"][-1]["announcement"] == {
        "task": "sum",
        "number": posted["number"],
        "title": posted["title"],
    }
    assert (followed.json()["answered"], followed.json()["closed"]) == (False, False)
    [own] = mine.json()
    assert [
        (message["from_asker"], message["body"], message["announcement"])
        for message in own["messages"]
    ] == [
        (False, "Up to 10^5.", None),
        (
            False,
            "Answered publicly in the announcement ‘On n’",  # noqa: RUF001
            question_now["messages"][-1]["announcement"],
        ),
        (True, "And m?", None),
    ]
    [shown] = page.json()
    assert (shown["title"], shown["answers_question"], shown["answers"]) == ("On n", True, None)


async def test_only_an_approved_contestant_asks(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 8)

    refused = await client.post(
        f"{CONTEST}/questions",
        json={"title": "t", "body": "b", "idempotency_key": KEY},
        headers=ORIGIN,
    )
    mine = await client.get(f"{CONTEST}/questions")

    assert (refused.status_code, refused.json()["code"]) == (403, "not_approved")
    assert mine.json() == []


async def test_a_signed_push_is_answered_and_then_publishes_the_thread_it_names(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    contestant = await contestant_of(client)
    secret = held_setup.settings.event_secret.get_secret_value()
    body = json.dumps(
        {
            "repository": {
                "name": f"spring.contestant{contestant.replace('-', '')}.desk",
                "owner": {"login": "acme"},
            },
            "issue": {"number": 1, "labels": [{"name": "question"}]},
        }
    ).encode()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    database = str(held_setup.settings.database_url).replace("postgresql+psycopg", "postgresql")
    async with await psycopg.AsyncConnection.connect(database, autocommit=True) as listening:
        await listening.execute("LISTEN unicon_live")

        answered = await client.post(
            EVENTS_PATH,
            content=body,
            headers={"X-Forgejo-Signature": signature, "X-Forgejo-Event": "issue_comment"},
        )
        heard = [notify.payload async for notify in listening.notifies(timeout=1.0)]

    assert answered.status_code == 204
    [nudge] = [json.loads(payload) for payload in heard]
    assert (nudge["kind"], nudge["contestant"]) == ("question", contestant)
    assert "user" not in nudge


async def test_the_stream_needs_a_session(client: httpx.AsyncClient) -> None:
    refused = await client.get("/api/v1/live")

    assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")


async def test_the_stream_writes_each_nudge_as_an_event_named_by_its_kind(
    client: httpx.AsyncClient, entered: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nudges(_session: uuid.UUID) -> AsyncIterator[Nudge | None]:
        yield None
        yield Nudge(NudgeKind.GRADING, "0192f4a4-7b7e-7000-8000-000000000001")
        yield None
        yield Nudge(NudgeKind.CHECKS, "acme/spring/sum#2")

    monkeypatch.setattr(unicon_live, "stream", nudges)

    answered = await client.get("/api/v1/live")

    assert answered.status_code == 200
    assert answered.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert answered.headers["cache-control"] == "no-cache"
    assert answered.headers["x-accel-buffering"] == "no"
    assert answered.text == (
        "retry: 5000\n\n"
        "event: grading\ndata: 0192f4a4-7b7e-7000-8000-000000000001\n\n"
        "event: checks\ndata: acme/spring/sum#2\n\n"
    )


async def test_a_contestant_entered_later_reads_the_announcements_too(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    await sign_in_as(client, entered, 7)
    await client.post(f"{CONTEST}/announcements", json=NOTE, headers=ORIGIN)
    entered.add_user(21, "dave")
    await enter(client, entered, held_setup, 21)

    home = await client.get(f"{CONTEST}/home/announcements")

    assert [note["title"] for note in home.json()] == ["Welcome"]


async def test_a_stream_unicon_refuses_is_an_error_answer_and_never_a_200(
    client: httpx.AsyncClient, entered: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = AsyncMock()
    refused.__anext__.side_effect = Unavailable("Forgejo did not answer.")
    monkeypatch.setattr(unicon_live, "stream", Mock(return_value=refused))

    answered = await client.get("/api/v1/live")

    assert (answered.status_code, answered.json()["code"]) == (503, "forgejo_unavailable")


async def test_a_push_whose_publish_fails_is_answered_and_the_failure_logged(
    client: httpx.AsyncClient,
    entered: FakeAdapters,
    held_setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = held_setup.settings.event_secret.get_secret_value()
    body = b'{"repository": {"name": "spring.contest", "owner": {"login": "acme"}}}'
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    async def failing(*args: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(unicon_events, "publish", failing)

    answered = await client.post(
        EVENTS_PATH,
        content=body,
        headers={"X-Forgejo-Signature": signature, "X-Forgejo-Event": "issues"},
    )

    assert answered.status_code == 204
    assert "events.publish_failed" in caplog.text


async def test_a_reply_can_mark_the_question_answered_and_sent_again_is_posted_once(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    desk = "contestant" + (await contestant_of(client)).replace("-", "")
    question = {"title": "Input size?", "body": "How big is n?", "idempotency_key": KEY}
    asked = await client.post(f"{CONTEST}/questions", json=question, headers=ORIGIN)
    again = await client.post(f"{CONTEST}/questions", json=question, headers=ORIGIN)
    await sign_in_as(client, entered, 7)
    replies = f"{CONTEST}/organise/questions/{desk}/{asked.json()['number']}/replies"
    reply = {"body": "Up to 10^5.", "idempotency_key": KEY, "mark": True}
    await client.post(replies, json=reply, headers=ORIGIN)
    replied = await client.post(replies, json=reply, headers=ORIGIN)

    assert again.json() == asked.json()
    assert [message["body"] for message in replied.json()["messages"]] == ["Up to 10^5."]
    assert (replied.json()["answered"], replied.json()["closed"]) == (True, True)

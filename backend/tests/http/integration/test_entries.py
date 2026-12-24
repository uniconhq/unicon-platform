"""Entering a mark for a submission's value, and reading the grading queue,
over HTTP. The route hands Unicon the mark as text.
"""

import uuid
from datetime import UTC, datetime
from fractions import Fraction
from typing import Any

import httpx
import pytest

from tests.http.integration.conftest import ORIGIN, TASK, publish
from unicon.domain.errors import InvalidMark, MarkChanged
from unicon.domain.names import ContestantOwner
from unicon.services.results import entries, entry_queue
from unicon.testing import FakeAdapters

AT = datetime(2026, 9, 26, 14, 0, tzinfo=UTC)
CONTESTANT = uuid.UUID("0199a2c1-6b7e-7c3a-9f10-5d2e4b8a6c31")
ENTER = f"{TASK}/organise/submissions/3/entries"
QUEUE = f"{TASK}/organise/queue"
LIMITS = {"at_least": "0", "at_most": "10"}


def _mark(value: str, mark: Fraction | None = None) -> entry_queue.QueuedMark:
    return entry_queue.QueuedMark(value, mark, Fraction(0), Fraction(10))


async def test_the_route_hands_unicon_the_mark_as_text_and_answers_what_was_kept(
    client: httpx.AsyncClient, sum_task: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    handed: list[tuple[Any, ...]] = []

    async def enter(
        organiser: Any, task: str, owner: Any, number: int, value: str, mark: str, *, seen: str
    ) -> entries.Entered:
        handed.append((task, owner, number, value, mark, seen))
        return entries.Entered(value, "7.5", 7, AT)

    monkeypatch.setattr(entries, "enter", enter)

    answer = await client.post(
        ENTER,
        params={"contestant": str(CONTESTANT)},
        json={"value": "review", "mark": "7.50", "seen": "4"},
        headers=ORIGIN,
    )

    assert answer.status_code == 200
    assert answer.json() == {
        "value": "review",
        "mark": "7.5",
        "by": 7,
        "at": "2026-09-26T14:00:00Z",
    }
    assert handed == [("acme/spring/sum", ContestantOwner(CONTESTANT), 3, "review", "7.50", "4")]


async def test_a_mark_unicon_refuses_is_invalid_mark_with_its_words(
    client: httpx.AsyncClient, sum_task: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def enter(*args: Any, seen: str | None) -> entries.Entered:
        raise InvalidMark("Enter a number from 0 to 10 for review, such as 0.")

    monkeypatch.setattr(entries, "enter", enter)

    answer = await client.post(
        ENTER,
        params={"contestant": str(CONTESTANT)},
        json={"value": "review", "mark": "11", "seen": None},
        headers=ORIGIN,
    )

    assert (answer.status_code, answer.json()["code"]) == (422, "invalid_mark")
    assert answer.json()["detail"] == "Enter a number from 0 to 10 for review, such as 0."


async def test_a_mark_changed_since_the_page_was_read_answers_with_what_it_is_now(
    client: httpx.AsyncClient, sum_task: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def enter(*args: Any, seen: str | None) -> entries.Entered:
        raise MarkChanged("Someone set the mark.", mark="7")

    monkeypatch.setattr(entries, "enter", enter)

    answer = await client.post(
        ENTER,
        params={"contestant": str(CONTESTANT)},
        json={"value": "review", "mark": "5", "seen": None},
        headers=ORIGIN,
    )

    assert (answer.status_code, answer.json()["code"]) == (409, "mark_changed")
    assert answer.json()["mark"] == "7"


@pytest.mark.parametrize("sent", [None, ""])
async def test_a_null_or_empty_mark_clears_it(
    client: httpx.AsyncClient,
    sum_task: FakeAdapters,
    monkeypatch: pytest.MonkeyPatch,
    sent: str | None,
) -> None:
    handed: list[str | None] = []

    async def enter(
        organiser: Any,
        task: str,
        owner: Any,
        number: int,
        value: str,
        mark: str | None,
        *,
        seen: None,
    ) -> entries.Entered:
        handed.append(mark)
        return entries.Entered(value, None, 7, AT)

    monkeypatch.setattr(entries, "enter", enter)
    body: dict[str, Any] = {"value": "review", "seen": None}
    if sent is not None:
        body["mark"] = sent

    answer = await client.post(
        ENTER, params={"contestant": str(CONTESTANT)}, json=body, headers=ORIGIN
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["mark"] is None
    assert handed == [None if sent is None else ""]


async def test_a_mark_sent_as_a_number_or_too_long_is_not_read(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    for body in (
        {"value": "review", "mark": 5, "seen": None},
        {"value": "review", "mark": "1" * 41, "seen": None},
        {"value": "review", "mark": "5"},
    ):
        answer = await client.post(
            ENTER, params={"contestant": str(CONTESTANT)}, json=body, headers=ORIGIN
        )
        assert answer.status_code == 422


async def test_a_value_with_no_entered_block_takes_no_mark(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await publish(client)

    answer = await client.post(
        ENTER,
        params={"contestant": str(CONTESTANT)},
        json={"value": "review", "mark": "5", "seen": None},
        headers=ORIGIN,
    )

    assert (answer.status_code, answer.json()["code"]) == (422, "invalid_mark")
    assert answer.json()["detail"] == (
        "review takes no entered mark: the task's live version gives it no entered block."
    )


async def test_the_queue_hands_unicon_the_task_and_answers_each_contestants_counted_submissions(
    client: httpx.AsyncClient, sum_task: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    handed: list[str] = []

    async def queue(organiser: Any, task: str) -> tuple[entry_queue.QueuedContestant, ...]:
        handed.append(task)
        counted = (("gradebook", "review"), ("main", "review"))
        return (
            entry_queue.QueuedContestant(
                ContestantOwner(CONTESTANT),
                "alice",
                AT,
                (
                    entry_queue.Queued(
                        1, counted, (_mark("review", Fraction(15, 2)), _mark("style"))
                    ),
                    entry_queue.Queued(2, (("main", "best"),), (_mark("review"), _mark("style"))),
                ),
            ),
        )

    monkeypatch.setattr(entry_queue, "queue", queue)

    answer = await client.get(QUEUE, headers=ORIGIN)

    assert answer.status_code == 200
    assert answer.json() == [
        {
            "contestant": {"id": str(CONTESTANT), "name": "alice"},
            "closed_at": "2026-09-26T14:00:00Z",
            "submissions": [
                {
                    "number": 1,
                    "counted_by": [
                        {"leaderboard": "gradebook", "column": "review"},
                        {"leaderboard": "main", "column": "review"},
                    ],
                    "marks": [
                        {"value": "review", "mark": "7.5", **LIMITS},
                        {"value": "style", "mark": None, **LIMITS},
                    ],
                },
                {
                    "number": 2,
                    "counted_by": [{"leaderboard": "main", "column": "best"}],
                    "marks": [
                        {"value": "review", "mark": None, **LIMITS},
                        {"value": "style", "mark": None, **LIMITS},
                    ],
                },
            ],
        }
    ]
    assert handed == ["acme/spring/sum"]


async def test_a_task_nothing_has_counted_has_an_empty_queue(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await publish(client)

    answer = await client.get(QUEUE, headers=ORIGIN)

    assert (answer.status_code, answer.json()) == (200, [])

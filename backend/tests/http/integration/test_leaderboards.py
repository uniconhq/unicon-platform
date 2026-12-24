"""The leaderboard, freeze and marks routes: each caller reads a leaderboard as its
audience lets them, a manager of the contest ends its freeze early, and a row's
marks on a task, frozen at the row's close.
"""

import re
from datetime import timedelta
from typing import Any

import httpx
import pytest

from tests.http.integration.conftest import (
    CONTEST,
    ORIGIN,
    TASK,
    contestant_of,
    read,
    run_contest,
    run_pipelines,
    sign_in_as,
    upload,
)
from tests.http.integration.test_runs import STARTER_RUN
from unicon.testing import FakeAdapters, FakeClock

PUBLIC = "/api/v1/public/contests/acme/spring/leaderboards"
LEADERBOARDS = f"{CONTEST}/leaderboards"
ORGANISED = f"{TASK}/organise/submissions/1"
MARKS = f"{TASK}/marks"
SETTINGS = """\
leaderboards:
  standings:
    title: Standings
    audience: {who: everyone}
    columns:
      picked: {block: latest, from: {results: sum}}
      score: {block: otherwise, of: [{value: [{column: picked}, score]}, 0]}
    sort: [{score: desc}]
    display: [{score: {decimals: 1}}]
  private:
    columns:
      tries: {block: count, over: {results: sum}}
    display: [tries]
"""
FREEZE = "freeze: {from: 2026-09-26T12:30:00Z, until: organisers}\n"
"""A freeze from half an hour after the tests' clock starts, inside the contest."""
MARKED = """\
leaderboards:
  final:
    columns:
      score: {value: [{block: latest, from: {results: sum}, where: {value: [sum, marked]}}, score]}
"""


async def _settings(
    client: httpx.AsyncClient, fake: FakeAdapters, leaderboards: str, marks: int = 0
) -> None:
    """acme/spring's settings with `leaderboards` and, given `marks`, that many
    marks on sum, written by ada, leaving carol signed in.
    """
    await sign_in_as(client, fake, 7)
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    content = re.sub(r"(?ms)^leaderboards:.*?(?=^\S|\Z)", "", settings["content"])
    content = content.rstrip("\n") + "\n" + leaderboards
    if marks:
        content = re.sub(r"(?m)^(\s*)- id: sum$", rf"\1- id: sum\n\1  marks: {marks}", content)
    written = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={"encoding": "utf-8", "content": content, "token": settings["token"], "confirm": True},
        headers=ORIGIN,
    )
    assert written.status_code == 200, written.text
    await sign_in_as(client, fake, 20)


async def _graded(
    client: httpx.AsyncClient, fake: FakeAdapters, key: str, verdict: str = "accepted"
) -> None:
    """A submission by the signed-in contestant, its pipeline run with its
    one run judged `verdict`.
    """
    made = await upload(client, fake, f"print({key!r})\n".encode())
    submitted = await client.post(
        f"{TASK}/submissions",
        json={
            "idempotency_key": key,
            "inputs": {
                "code": {"uploads": [made["id"]]},
                "language": {"value": "python"},
            },
        },
        headers=ORIGIN,
    )
    assert submitted.status_code == 201, submitted.text
    await run_pipelines(client, verdict=verdict)


def _standings(carols: str, told: bool, organiser: bool = False) -> dict[str, Any]:
    """The leaderboard for everyone with carol's row alone, her one
    submission accepted, as organisers, carol and a visitor read it; organisers alone
    are told the bounds."""
    counted: list[Any] | None = [{"task": "sum", "number": 1}] if told else None
    waiting: list[Any] | None = [] if told else None
    return {
        "key": "standings",
        "title": "Standings",
        "audience": {"who": "everyone", "rows": "all"},
        "headers": [
            {
                "name": "score",
                "decimals": 1,
                "at_least": "0" if organiser else None,
                "at_most": "1" if organiser else None,
                "self_reported": [],
            }
        ],
        "sort": [{"column": "score", "way": "desc"}],
        "dropped": [],
        "frozen_from": None,
        "rows": [
            {
                "place": 1,
                "contestant": {"id": carols, "name": "carol"},
                "cells": [
                    {
                        "column": "score",
                        "number": "1",
                        "text": None,
                        "outcome": None,
                        "hidden": False,
                        "counted": counted,
                        "waiting": waiting,
                    }
                ],
                "frozen": 0,
                "grading": 0 if told else None,
            }
        ],
        "as_organiser": organiser,
    }


async def test_each_caller_reads_the_leaderboards_its_audience_lets_them(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    carols = await contestant_of(client)
    await _settings(client, entered, SETTINGS)
    await _graded(client, entered, "key-0001-aaaa")

    mine = await client.get(LEADERBOARDS)
    one = await client.get(f"{LEADERBOARDS}/standings")
    not_hers = await client.get(f"{LEADERBOARDS}/private")
    client.cookies.clear()
    public = await client.get(PUBLIC)
    public_one = await client.get(f"{PUBLIC}/standings")
    public_private = await client.get(f"{PUBLIC}/private")
    await sign_in_as(client, entered, 7)
    organisers = await client.get(LEADERBOARDS)
    one_leaderboard = await client.get(f"{LEADERBOARDS}/standings")
    other = await client.get(f"{LEADERBOARDS}/nothing")
    organise = await client.get(f"{CONTEST}/organise/leaderboards")

    # Carol's one submission passed its one run, so the row's score is 1.
    # Carol is told what her own row's cells counted; a visitor is not.
    assert (mine.status_code, mine.json()) == (200, [_standings(carols, told=True)])
    assert one.json() == _standings(carols, told=True)
    assert (public.status_code, public.json()) == (200, [_standings(carols, told=False)])
    assert public_one.json() == _standings(carols, told=False)
    # The leaderboard with no audience is the organisers' alone.
    for refused in (not_hers, public_private):
        assert (refused.status_code, refused.json()["code"]) == (404, "not_found")
    assert organisers.status_code == 200, organisers.text
    standings, private = organisers.json()
    assert standings == one_leaderboard.json() == _standings(carols, told=True, organiser=True)
    assert private["rows"][0]["cells"] == [
        {
            "column": "tries",
            "number": "1",
            "text": None,
            "outcome": None,
            "hidden": False,
            "counted": [{"task": "sum", "number": 1}],
            "waiting": [],
        }
    ]
    assert (other.status_code, other.json()["code"]) == (404, "not_found")
    assert organise.status_code == 404


@pytest.mark.parametrize(
    ("visibility", "visitor", "stranger"),
    [("everyone", 200, 200), ("signed-in", 404, 200), ("hidden", 404, 404)],
)
async def test_an_archived_contest_shows_its_leaderboard_to_nobody_it_kept_out(
    client: httpx.AsyncClient,
    entered: FakeAdapters,
    visibility: str,
    visitor: int,
    stranger: int,
) -> None:
    await _settings(client, entered, SETTINGS)
    await sign_in_as(client, entered, 7)
    await run_contest(client, visibility=visibility)
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    archived = settings["content"].replace("state: published", "state: archived")
    written = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={
            "encoding": "utf-8",
            "content": archived,
            "token": settings["token"],
            "confirm": True,
        },
        headers=ORIGIN,
    )
    assert written.status_code == 200, written.text

    organiser = await client.get(LEADERBOARDS)
    client.cookies.clear()
    signed_out = await client.get(PUBLIC)
    await sign_in_as(client, entered, 20)
    own = await client.get(LEADERBOARDS)
    entered.add_user(40, "stranger")
    await sign_in_as(client, entered, 40)
    other = await client.get(LEADERBOARDS)

    assert (organiser.status_code, own.status_code) == (200, 200)
    assert (signed_out.status_code, other.status_code) == (visitor, stranger)


async def test_a_manager_of_the_contest_ends_its_freeze_early_asked_first(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    await _settings(client, entered, FREEZE + SETTINGS)
    clock.advance(timedelta(hours=1))
    await _graded(client, entered, "key-0001-aaaa")
    client.cookies.clear()
    frozen = (await client.get(f"{PUBLIC}/standings")).json()
    await sign_in_as(client, entered, 7)

    before = await client.get(f"{CONTEST}/freeze")
    asked = await client.post(f"{CONTEST}/freeze/end", json={}, headers=ORIGIN)
    ended = await client.post(f"{CONTEST}/freeze/end", json={"confirm": True}, headers=ORIGIN)
    again = await client.post(f"{CONTEST}/freeze/end", json={"confirm": True}, headers=ORIGIN)
    client.cookies.clear()
    after = (await client.get(f"{PUBLIC}/standings")).json()

    # A visitor reads every row as it stood at the freeze's from until the
    # freeze ends: carol's submission came after it, so it is frozen until then.
    assert frozen["frozen_from"] == "2026-09-26T12:30:00Z"
    assert before.json() == {
        "from": "2026-09-26T12:30:00Z",
        "until": "organisers",
        "active": True,
        "ended_by": None,
        "ended_by_name": None,
        "ended_at": None,
    }
    assert (asked.status_code, asked.json()["code"]) == (409, "confirmation_required")
    assert asked.json()["action"] == "end_freeze"
    assert ended.status_code == 200, ended.text
    assert {key: ended.json()[key] for key in ("active", "ended_by", "ended_by_name")} == {
        "active": False,
        "ended_by": 7,
        "ended_by_name": "ada",
    }
    assert again.json() == ended.json()
    assert after["frozen_from"] is None
    [frozen_row] = frozen["rows"]
    [after_row] = after["rows"]
    assert (frozen_row["cells"][0]["number"], frozen_row["frozen"]) == ("0", 1)
    assert (after_row["cells"][0]["number"], after_row["frozen"]) == ("1", 0)


async def test_the_contest_home_carries_the_contestants_own_row_of_each_leaderboard(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    carols = await contestant_of(client)
    await _settings(client, entered, SETTINGS)
    await _graded(client, entered, "key-0001-aaaa")

    home = (await client.get(f"{CONTEST}/home")).json()

    assert home["standing"] == [_standings(carols, told=True)]


async def test_a_contestant_marks_their_own_submissions_up_to_the_tasks_marks_until_their_close(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    await _settings(client, entered, MARKED, marks=1)
    await _graded(client, entered, "key-0001-aaaa")
    clock.advance(timedelta(minutes=1))
    await _graded(client, entered, "key-0002-bbbb", verdict="wrong_answer")

    page = await client.get(f"{TASK}/page")
    held = await client.get(MARKS)
    marked = await client.put(f"{MARKS}/1", headers=ORIGIN)
    again = await client.put(f"{MARKS}/1", headers=ORIGIN)
    over = await client.put(f"{MARKS}/2", headers=ORIGIN)
    missing = await client.put(f"{MARKS}/3", headers=ORIGIN)
    unmarked = await client.delete(f"{MARKS}/1", headers=ORIGIN)
    await client.put(f"{MARKS}/2", headers=ORIGIN)
    clock.advance(timedelta(hours=3))
    frozen = await client.put(f"{MARKS}/1", headers=ORIGIN)

    closes = "2026-09-26T15:00:00Z"
    assert page.json()["marks"] == 1
    assert held.json() == {"numbers": [], "most": 1, "closes_at": closes, "frozen": False}
    assert marked.json() == again.json() == {**held.json(), "numbers": [1]}
    assert (over.status_code, over.json()["code"], over.json()["limit"]) == (409, "mark_limit", 1)
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert unmarked.json() == held.json()
    assert (frozen.status_code, frozen.json()["code"]) == (403, "marks_frozen")
    assert (await client.get(MARKS)).json() == {
        "numbers": [2],
        "most": 1,
        "closes_at": closes,
        "frozen": True,
    }


async def test_a_task_no_leaderboard_reads_the_marks_of_takes_no_marks(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _settings(client, entered, SETTINGS)

    page = await client.get(f"{TASK}/page")
    refused = await client.get(MARKS)

    assert page.json()["marks"] is None
    assert (refused.status_code, refused.json()["code"]) == (409, "marks_off")


async def test_the_leaderboard_routes_need_a_session_but_the_public_ones(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    client.cookies.clear()

    answers = [
        await client.get(LEADERBOARDS),
        await client.get(MARKS),
        await client.put(f"{MARKS}/1", headers=ORIGIN),
    ]

    assert [(answer.status_code, answer.json()["code"]) for answer in answers] == [
        (401, "unauthenticated")
    ] * 3


async def test_a_save_of_the_contests_settings_refuses_a_leaderboard_at_its_path(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    content = re.sub(r"(?ms)^leaderboards:.*?(?=^\S|\Z)", "", settings["content"])
    shown_pick = SETTINGS.replace("display: [{score", "display: [picked, {score")

    refused = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={"content": content.rstrip("\n") + "\n" + shown_pick, "token": settings["token"]},
        headers=ORIGIN,
    )

    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_definition")
    assert [error["path"] for error in refused.json()["errors"]] == [
        ["leaderboards", "standings", "display", 0]
    ]


async def test_a_save_of_the_contests_settings_with_nothing_to_report_answers_no_notes(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    content = re.sub(r"(?ms)^leaderboards:.*?(?=^\S|\Z)", "", settings["content"])

    written = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={
            "content": content.rstrip("\n") + "\n" + SETTINGS,
            "token": settings["token"],
            "confirm": True,
        },
        headers=ORIGIN,
    )

    assert written.status_code == 200, written.text
    assert written.json()["notes"] == []


async def test_organisers_read_a_submission_scored_with_everything_filled_in(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    carols = await contestant_of(client)
    await _graded(client, entered, "key-0001-aaaa")
    own = (await client.get(f"{TASK}/submissions/1")).json()["grading"]
    refused = await client.get(ORGANISED, params={"contestant": carols})
    await sign_in_as(client, entered, 7)

    seen = await client.get(ORGANISED, params={"contestant": carols})

    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert seen.status_code == 200, seen.text
    grading = seen.json()["grading"]
    # Carol is shown her run with no id and an empty key, since the task's
    # `show` names neither input, and not the compile log; organisers
    # read every one of them, each value with when it shows and what it read.
    [mine] = own["runs"]
    [run] = grading["runs"]
    assert (own["status"], mine["id"], mine["key"], own["once"]["texts"]) == (
        "graded",
        None,
        {},
        {},
    )
    assert (grading["status"], run["id"], run["state"]) == ("done", STARTER_RUN, None)
    assert (run["outcomes"], run["texts"]) == (
        [
            {"word": "finished", "colour": "green", "title": "How it ended"},
            {"word": "accepted", "colour": "green", "title": "verdict"},
        ],
        {},
    )
    assert run["key"] == {"input": {"file": "1.in"}, "answer": {"file": "1.ans"}}
    by_title = {report["title"]: report for report in run["reports"]}
    assert by_title["Run time"] == {"title": "Run time", "unit": "ms", "number": "12"}
    assert list(grading["once"]["texts"]) == ["log"]
    [score] = grading["run_values"]
    assert (score["number"], score["show"], score["runs"]) == ("1", "always", [STARTER_RUN])
    assert grading["facts"] == {"seconds_late": "0", "seconds": "7200", "compiled": "1"}


async def test_organisers_pick_one_row_with_such_a_submission(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    carols = await contestant_of(client)
    await _graded(client, entered, "key-0001-aaaa")
    await sign_in_as(client, entered, 7)
    nobody = "0192f4a4-7b7e-7000-8000-000000000001"

    answers = [
        await client.get(ORGANISED),
        await client.get(ORGANISED, params={"contestant": "carol"}),
        await client.get(ORGANISED, params={"contestant": nobody}),
        await client.get(f"{TASK}/organise/submissions/2", params={"contestant": carols}),
    ]

    assert [(answer.status_code, answer.json()["code"]) for answer in answers] == [
        (422, "validation_error"),
        (422, "validation_error"),
        (404, "not_found"),
        (404, "not_found"),
    ]

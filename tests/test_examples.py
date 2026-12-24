"""The data in examples/ holds together, and a site that shows anything else
than it expects is found out. What the site really shows is for
tests/e2e/test_examples.py."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.examples import compare, limits, read, run, site
from tests.examples.people import Request
from tests.examples.play import WORDS, cells_of
from tests.examples.read import Contest

CONTESTS = {each.name: each for each in read.contests()}


@pytest.fixture(params=list(CONTESTS.values()), ids=list(CONTESTS))
def contest(request: pytest.FixtureRequest) -> Contest:
    assert isinstance(request.param, Contest)
    return request.param


def shown(row: dict[str, Any]) -> dict[str, Any]:
    """An expected row as the site would answer with it, numbers as text."""
    cells = {k: v for k, v in row.items() if k not in ("place", "who", "frozen")}
    return {
        "place": row["place"],
        "frozen": row.get("frozen") or 0,
        "cells": [
            {
                "column": name,
                "number": None
                if isinstance(value, str) or value is None
                else str(value),
                "text": value if isinstance(value, str) else None,
            }
            for name, value in cells.items()
        ],
    }


def got_for(look: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["who"]: cells_of(shown(row)) for row in look["rows"]}


def test_a_leaderboard_as_expected_is_right(contest: Contest) -> None:
    for look in contest.expected["leaderboards"]:
        assert compare.rows_differ("look", look["rows"], got_for(look)) == []


def test_any_other_score_or_place_is_found(contest: Contest) -> None:
    look = next(each for each in contest.expected["leaderboards"] if each["rows"])
    got = got_for(look)
    for row, name in [(r, n) for r in look["rows"] for n in r if n != "who"]:
        other = copy.deepcopy(look["rows"])
        changed = next(each for each in other if each["who"] == row["who"])
        changed[name] = 0.001 if row[name] is None else None
        wrong = compare.rows_differ("look", other, got)
        assert len(wrong) == 1, (row["who"], name)
        assert f"{row['who']}: {name} is" in wrong[0]


def test_a_missing_and_an_extra_row_are_found() -> None:
    rows = [{"place": 1, "who": "Ada", "score": 3}]
    assert compare.rows_differ("look", rows, {}) == ["look: no row for Ada"]
    got = {"Ada": {"place": 1, "score": "3"}, "Bo": {"place": 2, "score": "1"}}
    assert compare.rows_differ("look", rows, got) == [
        "look: a row for Bo, which none expects"
    ]


def test_every_file_a_contest_names_is_there(contest: Contest) -> None:
    for task in contest.tasks:
        assert contest.files(task).is_dir()
    for use in contest.workflows():
        assert read.workflow_request(use)["steps"]
    sent = [each for each in contest.events if "submit" in each]
    for event in sent:
        request = contest.request(event["submit"])
        given = site.inputs_of(request, event, contest.programs(event["submit"]))
        for value in given.values():
            files = value.values() if isinstance(value, dict) else [value]
            assert all(f.exists() for f in files if isinstance(f, Path)), event
    refused = {(r["at"], r["who"], r["task"]) for r in contest.expected["refused"]}
    assert refused <= {(e["at"], e["who"], e["submit"]) for e in sent}
    assert {each["why"] for each in contest.expected["refused"]} <= WORDS.keys()
    taken = len(contest.expected["submissions"])
    assert taken + len(refused) == len(sent)


def test_a_refusal_must_say_where_and_what() -> None:
    refused = {"at": "steps.read.with", "says": ["number"]}
    right = ("steps.read.with.memory_limit", "It takes a Number.")
    assert compare.refusal_differs(refused, [right]) == []
    for told in [
        [("steps.write.with", "It takes a number.")],
        [("steps.read.with", "It takes text.")],
        [],
    ]:
        assert len(compare.refusal_differs(refused, told)) == 1


def test_a_faster_clock_counts_the_contests_own_seconds() -> None:
    tree = {
        "block": "sub",
        "of": [{"value": ["win", "seconds"]}, {"value": ["win", "score"]}],
    }
    timed = {"block": "mul", "of": [{"value": ["win", "seconds"]}, 6]}
    assert site.slowed(tree, 6) == {
        "block": "sub",
        "of": [timed, {"value": ["win", "score"]}],
    }
    assert site.slowed({"fact": "seconds_late"}, 2) == {
        "block": "mul",
        "of": [{"fact": "seconds_late"}, 2],
    }


def test_the_cases_at_each_limit_are_built(tmp_path: Path) -> None:
    limits.build(tmp_path)
    given = read.read_yaml(tmp_path / "cases/limits/cases.yaml")["cases"]
    assert len({each["case"] for each in given}) == len(given)
    assert all(
        "expect" in each or "refused" in each or "sends" in each for each in given
    )


def test_the_small_set_is_there() -> None:
    contests, cases = run.small()
    assert {each.name for each in contests} == set(run.SMALL)
    assert len(cases) == sum(map(len, run.SMALL_CASES.values()))


def test_a_busy_site_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tests.examples.people.time.sleep", lambda _: None)
    asked: list[str] = []
    monkeypatch.setattr("tests.examples.people.too_busy", asked)
    answers = iter([httpx.Response(503), httpx.Response(502), httpx.Response(200)])
    sent: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return next(answers)

    asking = Request({}, httpx.MockTransport(answer))
    got = asking.fetch("http://site/submissions", method="POST", data={"key": "one"})
    assert got.ok
    assert sent == [b'{"key": "one"}'] * 3
    assert [each.split(" ", 1)[1] for each in asked] == [
        "503 POST /submissions",
        "502 POST /submissions",
    ]


def test_a_problem_with_an_input_is_told_at_that_input() -> None:
    found = site.told_of([{"input": "note", "message": "Too long."}])
    assert found == [("inputs.note", "Too long.")]


def test_a_refusal_is_not_asked_again() -> None:
    asking = Request({}, httpx.MockTransport(lambda _: httpx.Response(409)))
    assert asking.fetch("http://site/submissions", method="POST").status == 409

"""What a regrade of many changed, over HTTP: the contest's regrades read each
task's latest one summed up by what it did to each submission, and the feed
read by it gives its gradings each with the earlier and new attempt.
"""

import uuid
from fractions import Fraction
from typing import Any

import httpx
import pytest

from tests.http.integration.conftest import (
    CONTEST,
    ORIGIN,
    SUM,
    TASK,
    add_task,
    edit_task,
    run_pipelines,
    sign_in_as,
    upload,
)
from unicon.domain import leaderboards, names
from unicon.domain import regrades as regrades_domain
from unicon.domain.ids import PublicationId, TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, Scope
from unicon.services.results import regrades as regrades_service
from unicon.testing import FakeAdapters, Setup

SOURCE = b"print(sum(map(int, input().split())))\n"
REGRADES = f"{CONTEST}/gradings/regrades"
FEED = f"{CONTEST}/gradings"


async def _submit(client: httpx.AsyncClient, fake: FakeAdapters, key: str) -> str:
    """A submission of acme/spring/sum by whoever is signed in; its grading."""
    made = await upload(client, fake, SOURCE)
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
    grading: str = submitted.json()["grading"]["id"]
    return grading


async def _report(client: httpx.AsyncClient, verdict: str) -> None:
    """Every pipeline started run to its report, each run judged `verdict`."""
    await run_pipelines(client, verdict)


async def test_a_rejudge_is_summed_up_and_its_gradings_read_with_what_it_changed(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submit(client, entered, "key-0001-aaaa")
    await _report(client, "accepted")
    await sign_in_as(client, entered, 7)

    rejudged = await client.post(f"{TASK}/rejudge", headers=ORIGIN)
    # The new attempt reuses nothing, so it runs every step.
    await run_pipelines(client)
    summed = await client.get(REGRADES)
    regrade = rejudged.json()["regrade"]
    regraded = await client.get(FEED, params={"regrade": regrade, "change": "regraded"})
    new = await client.get(FEED, params={"regrade": regrade, "change": "new"})
    unnamed = await client.get(FEED, params={"change": "regraded"})

    assert rejudged.status_code == 200, rejudged.text
    assert (rejudged.json()["queued"], rejudged.json()["over_limit"]) == (1, 0)
    assert summed.status_code == 200, summed.text
    (summary,) = summed.json()
    assert summary["id"] == regrade
    assert (summary["task"], summary["label"], summary["cause"]) == ("sum", "A", "rejudge")
    assert summary["publication"] == rejudged.json()["publication"]
    assert (summary["started_by"], summary["started_by_name"]) == (7, "ada")
    assert (summary["total"], summary["graded"], summary["running"]) == (1, 1, False)
    assert summary["counts"] == {
        "regraded": 1,
        "new": 0,
        "running": 0,
        "failed": 0,
        "over_limit": 0,
    }
    (row,) = regraded.json()
    grading = row["grading"]
    assert (grading["attempt"], grading["regrade"], row["task"]) == (2, summary["id"], "sum")
    assert grading["change"] == {"change": "regraded", "earlier": 1, "now": 2}
    assert new.json() == [] and unnamed.json() == []

    dismissed = await client.post(f"{TASK}/regrades/{summary['id']}/dismiss", headers=ORIGIN)
    gone = await client.get(REGRADES)
    unknown = await client.post(
        f"{TASK}/regrades/0192f4a4-7b7e-7000-8000-000000000001/dismiss", headers=ORIGIN
    )

    assert dismissed.status_code == 204, dismissed.text
    assert gone.json() == []
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")


async def test_an_observer_reads_only_their_tasks_regrades_and_dismisses_none(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submit(client, entered, "key-0001-aaaa")
    await _report(client, "accepted")
    await sign_in_as(client, entered, 7)
    await add_task(client, entered, "product")
    rejudged = await client.post(f"{TASK}/rejudge", headers=ORIGIN)
    regrade = rejudged.json()["regrade"]
    entered.add_user(30, "dave")
    await entered.orgs.grant_role(30, SUM, Role.OBSERVER)
    entered.add_user(31, "erin")
    await entered.orgs.grant_role(31, Scope("acme", "spring", "product"), Role.OBSERVER)

    await sign_in_as(client, entered, 30)
    seen = await client.get(REGRADES)
    dismissed = await client.post(f"{TASK}/regrades/{regrade}/dismiss", headers=ORIGIN)
    await sign_in_as(client, entered, 31)
    elsewhere = await client.get(REGRADES)
    feed = await client.get(FEED, params={"regrade": regrade})

    assert [summary["id"] for summary in seen.json()] == [regrade]
    assert (dismissed.status_code, dismissed.json()["code"]) == (403, "forbidden")
    assert (elsewhere.status_code, elsewhere.json()) == (200, [])
    assert (feed.status_code, feed.json()) == (200, [])
    await sign_in_as(client, entered, 7)
    assert [summary["id"] for summary in (await client.get(REGRADES)).json()] == [regrade]


async def test_a_run_tasks_regrade_is_read_by_each_value_it_changed(
    client: httpx.AsyncClient, sum_task: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    regrade = uuid.UUID("0199a2c1-6b7e-7c3a-9f10-5d2e4b8a6c31")
    grading = uuid.UUID("0199a2c1-6b7e-7c3a-9f10-5d2e4b8a6c32")
    handed: list[tuple[str, uuid.UUID]] = []
    # A manager of the contest is given each leaderboard reading the task, every
    # row's place and cells before and after, what still regrades and what
    # the cell after waits on, and a leaderboard it cannot compare as unread;
    # anyone else is given null.
    contestant = uuid.UUID("0199a2c1-6b7e-7c3a-9f10-5d2e4b8a6c33")
    gradebook = regrades_domain.LeaderboardDiff(
        leaderboard="gradebook",
        title="Gradebook",
        headers=(
            leaderboards.Header("st2", None),
            leaderboards.Header("total", 2, Fraction(0), Fraction(100), (("sum", "total"),)),
        ),
        sort=(("total", "desc"),),
        rows=(
            regrades_domain.RowDiff(
                names.ContestantOwner(contestant),
                "carol",
                1,
                2,
                (
                    regrades_domain.CellDiff("st2", Fraction(1), Fraction(0)),
                    regrades_domain.CellDiff(
                        "total", Fraction(100), None, (leaderboards.Counted("sum", 4),)
                    ),
                ),
                (leaderboards.Counted("sum", 4),),
            ),
        ),
    )
    standings = regrades_domain.LeaderboardDiff("standings", "Standings", (), (), (), unread=True)
    diffs: list[tuple[regrades_domain.LeaderboardDiff, ...] | None] = [None, (gradebook, standings)]

    async def run_summary(
        organiser: Any, task: str, asked: uuid.UUID
    ) -> regrades_service.RunSummary:
        handed.append((task, asked))
        return regrades_service.RunSummary(
            id=asked,
            task=TaskId(task),
            cause=regrades_domain.RegradeCause.SAVE,
            publication=PublicationId("acme/spring/sum#2"),
            total=9,
            running=1,
            failed=0,
            unread=2,
            changed=(
                regrades_service.SubmissionChange(
                    grading=grading,
                    owner=ContestantOwner(contestant),
                    name="carol",
                    number=3,
                    values=(
                        regrades_domain.ValueChange("st2", Fraction(1), Fraction(1, 3)),
                        regrades_domain.ValueChange(
                            "verdict",
                            None,
                            None,
                            outcome_before={"word": "accepted", "colour": "green"},
                            outcome_after={"word": "wrong_answer", "colour": "red"},
                        ),
                    ),
                ),
                regrades_service.SubmissionChange(
                    grading=grading,
                    owner=ContestantOwner(contestant),
                    name="carol",
                    number=4,
                    values=(),
                ),
            ),
            more_changed=5,
            leaderboards=diffs[len(handed) - 1],
        )

    monkeypatch.setattr(regrades_service, "run_summary", run_summary)

    answer = await client.get(f"{TASK}/regrades/{regrade}")
    managed = await client.get(f"{TASK}/regrades/{regrade}")

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "id": str(regrade),
        "cause": "save",
        "publication": 2,
        "total": 9,
        "running": 1,
        "failed": 0,
        "unread": 2,
        "changed": [
            {
                "grading": str(grading),
                "contestant": {"id": str(contestant), "name": "carol"},
                "number": 3,
                "values": [
                    {
                        "name": "st2",
                        "before": "1",
                        "after": "0.333333333333333333333333333333",
                        "waiting": False,
                        "text_before": None,
                        "text_after": None,
                        "outcome_before": None,
                        "outcome_after": None,
                    },
                    {
                        "name": "verdict",
                        "before": None,
                        "after": None,
                        "waiting": False,
                        "text_before": None,
                        "text_after": None,
                        "outcome_before": {"word": "accepted", "colour": "green"},
                        "outcome_after": {"word": "wrong_answer", "colour": "red"},
                    },
                ],
            },
            {
                "grading": str(grading),
                "contestant": {"id": str(contestant), "name": "carol"},
                "number": 4,
                "values": [],
            },
        ],
        "more_changed": 5,
        "leaderboards": None,
    }
    assert managed.json()["leaderboards"] == [
        {
            "leaderboard": "gradebook",
            "title": "Gradebook",
            "headers": [
                {
                    "name": "st2",
                    "decimals": None,
                    "at_least": None,
                    "at_most": None,
                    "self_reported": [],
                },
                {
                    "name": "total",
                    "decimals": 2,
                    "at_least": "0",
                    "at_most": "100",
                    "self_reported": [{"task": "sum", "value": "total"}],
                },
            ],
            "sort": [{"column": "total", "way": "desc"}],
            "rows": [
                {
                    "contestant": {"id": str(contestant), "name": "carol"},
                    "place_before": 1,
                    "place_after": 2,
                    "cells": [
                        {
                            "column": "st2",
                            "before": "1",
                            "after": "0",
                            "waiting": [],
                            "text_before": None,
                            "text_after": None,
                            "outcome_before": None,
                            "outcome_after": None,
                        },
                        {
                            "column": "total",
                            "before": "100",
                            "after": None,
                            "waiting": [{"task": "sum", "number": 4}],
                            "text_before": None,
                            "text_after": None,
                            "outcome_before": None,
                            "outcome_after": None,
                        },
                    ],
                    "regrading": [{"task": "sum", "number": 4}],
                }
            ],
            "unread": False,
        },
        {
            "leaderboard": "standings",
            "title": "Standings",
            "headers": [],
            "sort": [],
            "rows": [],
            "unread": True,
        },
    ]
    assert handed == [("acme/spring/sum", regrade)] * 2


async def test_a_saves_regrade_is_read_by_the_value_it_changed(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    await _submit(client, entered, "key-0001-aaaa")
    await _report(client, "accepted")
    await sign_in_as(client, entered, 7)
    await edit_task(client, "time_limit: 2", "time_limit: 1")
    await held_setup.settle()
    await _report(client, "wrong_answer")
    (summary,) = (await client.get(REGRADES)).json()

    answer = await client.get(f"{TASK}/regrades/{summary['id']}")
    unknown = await client.get(f"{TASK}/regrades/{uuid.uuid4()}")

    assert answer.status_code == 200, answer.text
    read = answer.json()
    assert (read["cause"], read["publication"], read["total"], read["running"]) == (
        "save",
        2,
        1,
        0,
    )
    (changed,) = read["changed"]
    assert changed["number"] == 1
    assert [(value["name"], value["before"], value["after"]) for value in changed["values"]] == [
        ("score", "1", "0")
    ]
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")

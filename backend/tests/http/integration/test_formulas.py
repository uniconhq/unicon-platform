"""A formula's line checked as it is written, for a task's value or a
leaderboard's column, and a stored formula read back with Unicon's text.
"""

from typing import Any

import httpx

from tests.http.integration.conftest import CONTEST, ORIGIN, TASK, prepared, read, sign_in_as
from unicon.testing import FakeAdapters

CHECK = "/api/v1/formulas/check"
TASK_PLACE: dict[str, Any] = {
    "value": "total",
    "values": {"half": {"block": "div", "of": [1, 2]}},
    "groups": ["sample"],
    "columns": {"passed": "number", "verdict": "text"},
    "keys": {"input": ["tests/1.in"], "seed": [1, 2]},
}
LEADERBOARD_PLACE: dict[str, Any] = {
    "leaderboard": "main",
    "column": "total",
    "leaderboards": {"main": {"rank": 1}, "old": {"points": 1}},
    "tasks": ["sum", "two-sum"],
}


async def _check(client: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Response:
    return await client.post(CHECK, json=body, headers=ORIGIN)


async def test_a_values_line_is_checked_among_the_tasks_values(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)

    checked = await _check(client, {"text": "half + 1.5", "where": "task", "task": TASK_PLACE})

    assert checked.status_code == 200, checked.text
    assert checked.json() == {
        "tree": {"block": "add", "of": [{"value": "half"}, 1.5]},
        "problems": [],
        "kind": "number",
        "words": checked.json()["words"],
        "names": ["half"],
        "kinds": {"half": "number", "total": "number"},
    }
    assert checked.json()["words"]


async def test_a_problem_is_at_the_span_of_the_text_it_is_about(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)

    unknown = await _check(client, {"text": "half + nope", "where": "task", "task": TASK_PLACE})
    unread = await _check(client, {"text": "half +", "where": "task", "task": TASK_PLACE})

    assert [problem["at"] for problem in unknown.json()["problems"]] == [[7, 11]]
    assert unknown.json()["problems"][0]["text"]
    assert unread.json()["tree"] is None
    assert unread.json()["kind"] is None
    assert [problem["at"] for problem in unread.json()["problems"]] == [[6, 6]]


async def test_a_weights_text_keys_match_the_runs_after_the_trip_through_json(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    text = 'count(all, weights: {input: {"tests/1.in": 3}})'

    checked = await _check(client, {"text": text, "where": "task", "task": TASK_PLACE})

    assert checked.json()["problems"] == []
    assert checked.json()["tree"]["weights"] == {"input": {"tests/1.in": 3}}


async def test_a_columns_line_is_checked_among_the_contests_leaderboards(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    place = {**LEADERBOARD_PLACE, "task_values": {"sum": {"score": 1}}}

    checked = await _check(
        client,
        {"text": "latest(sum).score + old.points", "where": "leaderboard", "leaderboard": place},
    )
    missing = await _check(
        client,
        {"text": "latest(sum).nope", "where": "leaderboard", "leaderboard": place},
    )

    assert checked.status_code == 200, checked.text
    assert checked.json()["problems"] == []
    assert checked.json()["tree"] == {
        "block": "add",
        "of": [
            {"value": [{"block": "latest", "from": {"results": "sum"}}, "score"]},
            {"column": ["old", "points"]},
        ],
    }
    assert checked.json()["names"] == ["sum", "old.points"]
    assert checked.json()["kinds"]["total"] == "number"
    assert [problem["at"] for problem in missing.json()["problems"]] == [[12, 16]]


async def test_a_body_whose_place_does_not_match_what_it_carries_is_refused(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)

    bodies: list[dict[str, Any]] = [
        {"text": "1", "where": "task"},
        {"text": "1", "where": "leaderboard", "task": TASK_PLACE},
        {"text": "1", "where": "task", "task": TASK_PLACE, "leaderboard": LEADERBOARD_PLACE},
    ]

    for body in bodies:
        assert (await _check(client, body)).status_code == 422


async def test_a_place_carrying_too_many_values_keys_or_leaderboards_is_refused(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    many = {f"v{each}": 1 for each in range(1_001)}

    bodies: list[dict[str, Any]] = [
        {"text": "1", "where": "task", "task": {**TASK_PLACE, "values": many}},
        {
            "text": "1",
            "where": "task",
            "task": {**TASK_PLACE, "keys": {name: [1] for name in many}},
        },
        {
            "text": "1",
            "where": "leaderboard",
            "leaderboard": {
                **LEADERBOARD_PLACE,
                "leaderboards": {name: {} for name in list(many)[:101]},
            },
        },
    ]

    for body in bodies:
        assert (await _check(client, body)).status_code == 422


async def test_checking_a_line_needs_a_session(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    client.cookies.clear()

    refused = await _check(client, {"text": "1", "where": "task", "task": TASK_PLACE})

    assert refused.status_code == 401


async def test_a_tasks_stored_values_read_back_with_unicons_text(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    read_back = await read(client, f"{TASK}/request")

    formulas = read_back["formulas"]

    assert set(formulas) == set(read_back["request"]["scoring"]["values"])
    assert formulas["score"]["kind"] == "number"
    assert formulas["score"]["text"]


async def test_a_contests_columns_read_back_with_unicons_text(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    read_back = await read(client, f"{CONTEST}/settings")
    values = read_back["values"]
    values["leaderboards"] = [
        {"key": "main", "columns": [{"name": "total", "formula": {"block": "add", "of": [1, 2]}}]}
    ]
    written = await prepared(
        client,
        await client.put(
            f"{CONTEST}/settings",
            json={"values": values, "token": read_back["token"]},
            headers=ORIGIN,
        ),
    )
    assert written.status_code == 200, written.text

    after = await read(client, f"{CONTEST}/settings")

    assert after["formulas"] == {"main": {"total": "1 + 2"}}


async def test_a_task_name_that_is_no_name_is_answered_like_any_other(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)

    for name in ("", "1(", "1(a+)+$"):
        place = {**LEADERBOARD_PLACE, "tasks": [name]}
        body = {"text": f"1{'a' * 5_000}!", "where": "leaderboard", "leaderboard": place}
        checked = await _check(client, body)

        assert checked.status_code == 200, checked.text
        assert checked.json()["problems"]

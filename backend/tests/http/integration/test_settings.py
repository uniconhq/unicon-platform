"""A contest's settings as their form's values through the routes, and a
task's as its request: read by an observer, a contest's saved by a manager
with nothing else changed, and the refusals a save meets.
"""

from typing import Any

import httpx

from tests.http.integration.conftest import (
    CONTEST,
    ORIGIN,
    SPRING,
    TASK,
    prepared,
    read,
    sign_in_as,
)
from unicon.domain.roles import Role
from unicon.testing import FakeAdapters


async def _put(client: httpx.AsyncClient, values: dict[str, Any], token: str | None) -> Any:
    response = await client.put(
        f"{CONTEST}/settings", json={"values": values, "token": token}, headers=ORIGIN
    )
    return await prepared(client, response)


async def test_saving_the_contests_values_changes_only_what_the_form_changed(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    before = await read(client, f"{CONTEST}/files/contest.yaml")
    read_back = await read(client, f"{CONTEST}/settings")
    assert read_back["machines"] == [{"id": "ours", "name": "Our machines (Unicon)"}]
    assert read_back["pool"] == "ours"
    values = read_back["values"]
    values["description"] = "Two hours"

    written = await _put(client, values, read_back["token"])

    assert written.status_code == 200
    assert written.json()["version"]
    after = await read(client, f"{CONTEST}/files/contest.yaml")
    assert after["content"] == before["content"] + "description: Two hours\n"


async def test_a_task_reads_its_request_and_saves_it_with_the_task(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    read_back = await read(client, f"{TASK}/request")
    request = read_back["request"]
    assert request["workflow"] == "unicon/classic@v6"
    assert "score" in request["scoring"]["values"]
    request["name"] = "Sum of Three"

    saved = await client.post(
        f"{TASK}/save",
        json={"request": {"request": request, "token": read_back["token"]}},
        headers=ORIGIN,
    )
    saved = await prepared(client, saved)

    assert saved.status_code == 200, saved.text
    after = await read(client, f"{TASK}/request")
    assert after["request"]["name"] == "Sum of Three"
    assert after["token"] != read_back["token"]
    stale = await client.post(
        f"{TASK}/save",
        json={"request": {"request": request, "token": read_back["token"]}},
        headers=ORIGIN,
    )
    assert (stale.status_code, stale.json()["code"]) == (409, "conflict")


async def test_a_stale_token_is_a_conflict(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    settings = await read(client, f"{CONTEST}/settings")
    moved = {**settings["values"], "description": "Two hours"}
    assert (await _put(client, moved, settings["token"])).status_code == 200

    stale = await _put(client, settings["values"], settings["token"])

    assert stale.status_code == 409
    assert stale.json()["code"] == "conflict"


async def test_a_managers_change_to_an_admin_only_key_is_refused(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await sum_task.orgs.grant_role(8, SPRING, Role.MANAGER)
    await sign_in_as(client, sum_task, 8)
    settings = await read(client, f"{CONTEST}/settings")

    refused = await _put(client, {**settings["values"], "name": "Autumn"}, settings["token"])

    assert refused.status_code == 403
    assert refused.json()["code"] == "admin_only"
    assert refused.json()["keys"] == ["name"]


async def test_two_leaderboards_with_one_key_are_refused_at_that_key(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    settings = await read(client, f"{CONTEST}/settings")
    leaderboard = {"key": "main", "title": "Main"}

    refused = await _put(
        client,
        {**settings["values"], "leaderboards": [leaderboard, leaderboard]},
        settings["token"],
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_definition"
    assert [error["path"] for error in refused.json()["errors"]] == [["leaderboards", "main"]]


async def test_an_observer_reads_the_values_and_may_not_save_them(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    sum_task.add_user(9, "carol")
    await sum_task.orgs.grant_role(9, SPRING, Role.OBSERVER)
    await sign_in_as(client, sum_task, 9)
    settings = await read(client, f"{CONTEST}/settings")

    refused = await _put(client, settings["values"], settings["token"])

    assert refused.status_code == 403


async def test_reading_the_settings_needs_a_role_there(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    sum_task.add_user(9, "carol")
    await sign_in_as(client, sum_task, 9)

    refused = await client.get(f"{CONTEST}/settings")

    assert refused.status_code in (403, 404)


async def test_the_settings_say_what_keeps_the_contest_from_opening_and_what_a_way_in_takes(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    settings = await read(client, f"{CONTEST}/settings")

    assert settings["opening"] == [
        {"text": "A · sum: it is not published yet.", "task": "sum", "card": None}
    ]
    assert settings["defaults"] == {
        "ways": [{"signup": {}}],
        "approval": {"invite": "auto", "signup": "manual"},
    }


def _nested(deep: int) -> Any:
    tree: Any = 1
    for _ in range(deep):
        tree = {"block": "not", "of": tree}
    return tree


async def test_values_nested_too_deep_are_refused_as_any_wrong_value_is(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    token = (await read(client, f"{CONTEST}/settings"))["token"]

    async def answered(tree: Any) -> list[tuple[int, str]]:
        saved = await _put(client, {"name": "Spring", "leaderboards": tree}, token)
        checked = await client.post(
            "/api/v1/formulas/check",
            json={
                "text": "deep",
                "where": "task",
                "task": {"value": "total", "values": {"deep": tree}},
            },
            headers=ORIGIN,
        )
        return [(each.status_code, each.json().get("code", "")) for each in (saved, checked)]

    assert await answered(_nested(149)) == [(422, "invalid_definition"), (200, "")]
    assert await answered(_nested(151)) == [(422, "validation_error"), (422, "validation_error")]
    assert await answered(_nested(900)) == [(422, "validation_error"), (422, "validation_error")]

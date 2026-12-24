"""Taking a task out of its contest through the routes: a task nobody
submitted to is removed, one with a submission is withdrawn, and a request that
would now do the other than the organiser confirmed is refused.
"""

import httpx

from tests.http.integration.conftest import CONTEST, ORIGIN, SUM, TASK, sign_in_as, upload
from unicon.domain.roles import Role
from unicon.testing import FakeAdapters

STANDINGS = f"{CONTEST}/organise/tasks"


async def _submit(client: httpx.AsyncClient, fake: FakeAdapters, key: str) -> httpx.Response:
    made = await upload(client, fake, f"print({key!r})\n".encode())
    return await client.post(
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


async def _standing(client: httpx.AsyncClient) -> tuple[bool, int, str | None]:
    (row,) = (await client.get(STANDINGS)).json()
    return row["withdrawn"], row["submissions"], row["take_out"]


async def test_a_task_nobody_submitted_to_is_removed(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)
    assert await _standing(client) == (False, 0, "remove")

    removed = await client.post(f"{TASK}/take-out", json={"confirmed": "remove"}, headers=ORIGIN)

    assert removed.status_code == 200, removed.text
    assert removed.json() == {"done": "remove"}
    assert (await client.get(STANDINGS)).json() == []
    assert (await client.get(f"{CONTEST}/tasks")).json() == []


async def test_a_task_the_settings_do_not_list_is_removed_from_its_own_list(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)
    assert (await client.get(f"{STANDINGS}/unlisted")).json() == []
    [settings] = [repo for repo in entered.state.repos.values() if "contest.yaml" in repo.files]
    listed = b"tasks:\n- id: sum\n"
    assert listed in settings.files["contest.yaml"]
    settings.files["contest.yaml"] = settings.files["contest.yaml"].replace(listed, b"tasks: []\n")

    assert (await client.get(f"{STANDINGS}/unlisted")).json() == [
        {"task": {"name": "sum"}, "submissions": 0}
    ]
    removed = await client.post(f"{TASK}/take-out", json={"confirmed": "remove"}, headers=ORIGIN)
    assert removed.status_code == 200, removed.text
    assert (await client.get(f"{STANDINGS}/unlisted")).json() == []


async def test_a_task_with_a_submission_is_withdrawn_from_contestants_until_put_back(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    submitted = await _submit(client, entered, "key-0001-aaaa")
    assert submitted.status_code == 201, submitted.text
    await sign_in_as(client, entered, 7)
    assert await _standing(client) == (False, 1, "withdraw")

    changed = await client.post(f"{TASK}/take-out", json={"confirmed": "remove"}, headers=ORIGIN)
    withdrawn = await client.post(
        f"{TASK}/take-out", json={"confirmed": "withdraw"}, headers=ORIGIN
    )

    assert changed.status_code == 409, changed.text
    assert (changed.json()["code"], changed.json()["submissions"]) == ("take_out_changed", 1)
    assert changed.json()["take_out"] == "withdraw"
    assert withdrawn.json() == {"done": "withdraw"}
    assert await _standing(client) == (True, 1, None)

    await sign_in_as(client, entered, 20)
    home = (await client.get(f"{CONTEST}/home")).json()
    refused = await _submit_refused(client)
    assert home["tasks"] == []
    assert (await client.get(f"{TASK}/page")).status_code == 404
    assert (refused.status_code, refused.json()["code"]) == (403, "task_withdrawn")

    await sign_in_as(client, entered, 7)
    returned = await client.post(f"{TASK}/put-back", headers=ORIGIN)

    assert returned.status_code == 200, returned.text
    assert returned.json() == {"notes": []}
    assert await _standing(client) == (False, 1, "withdraw")
    await sign_in_as(client, entered, 20)
    assert [task["name"] for task in (await client.get(f"{CONTEST}/home")).json()["tasks"]] == [
        "sum"
    ]


async def _submit_refused(client: httpx.AsyncClient) -> httpx.Response:
    """A submit of typed values alone, which a withdrawn task refuses before
    any upload is asked for.
    """
    return await client.post(
        f"{TASK}/submissions",
        json={"idempotency_key": "key-0002-bbbb", "inputs": {"language": {"value": "python"}}},
        headers=ORIGIN,
    )


async def test_only_a_manager_of_the_contest_takes_a_task_out(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    refused = await client.post(f"{TASK}/take-out", json={"confirmed": "remove"}, headers=ORIGIN)
    put_back = await client.post(f"{TASK}/put-back", headers=ORIGIN)

    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert (put_back.status_code, put_back.json()["code"]) == (403, "forbidden")


async def test_a_manager_of_the_task_alone_does_not_take_it_out(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    entered.add_user(30, "dave")
    await entered.orgs.grant_role(30, SUM, Role.MANAGER)
    await sign_in_as(client, entered, 30)

    rejudged = await client.post(f"{TASK}/rejudge", headers=ORIGIN)
    refused = await client.post(f"{TASK}/take-out", json={"confirmed": "remove"}, headers=ORIGIN)
    put_back = await client.post(f"{TASK}/put-back", headers=ORIGIN)

    assert rejudged.status_code == 200, rejudged.text
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert (put_back.status_code, put_back.json()["code"]) == (403, "forbidden")
    await sign_in_as(client, entered, 7)
    assert await _standing(client) == (False, 0, "remove")

"""Whether a task is released to the caller: no such task before its first
publication, and its page once it is published in a running contest.
"""

import re

import httpx

from tests.http.integration.conftest import (
    CONTEST,
    ORIGIN,
    add_task,
    publish,
    read,
    run_contest,
    sign_in_as,
)
from unicon.testing import FakeAdapters


async def test_a_task_is_released_to_a_person_once_it_is_published_scheduled_and_the_contest_runs(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    # A task made once the contest is open, then published.
    await run_contest(client)
    product = await add_task(client, sum_task, "product")
    await sign_in_as(client, sum_task, 8)
    before = await client.get(f"{product}/page")

    await sign_in_as(client, sum_task, 7)
    await publish(client, product)
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    scheduled = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={
            "content": re.sub(
                r"(?m)^(\s*- id: product\n)\s+release_at: .*\n", r"\1", settings["content"]
            ),
            "token": settings["token"],
            "confirm": True,
        },
        headers=ORIGIN,
    )
    assert scheduled.status_code == 200, scheduled.text
    await sign_in_as(client, sum_task, 8)
    after = await client.get(f"{product}/page")

    assert (before.status_code, before.json()["detail"]) == (404, "There is no such task.")
    assert after.json()["release"] == {
        "released": True,
        "visible": True,
        "open": False,
        "closed": "not_approved",
    }

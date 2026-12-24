"""A grading that ends in `system_error` is tried again once by itself, over
HTTP: the sweep a minute after the failure starts the retry, and the
organiser's list of the task's gradings marks the new attempt `automatic`.
"""

from datetime import timedelta

import httpx
import pytest

from tests.http.integration.conftest import ORIGIN, TASK, sign_in_as, stuck, swept, upload
from unicon.testing import (
    APP_URL,
    FORGEJO_URL,
    FakeAdapters,
    FakeClock,
    Settings,
    settings_for_tests,
)

SOURCE = b"print(sum(map(int, input().split())))\n"


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        retry_failed=True,
    )


async def test_the_sweep_retries_a_stuck_grading_and_the_list_says_the_platform_did(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    made = await upload(client, entered, SOURCE)
    submitted = await client.post(
        f"{TASK}/submissions",
        json={
            "idempotency_key": "key-0001-aaaa",
            "inputs": {
                "code": {"uploads": [made["id"]]},
                "language": {"value": "python"},
            },
        },
        headers=ORIGIN,
    )
    assert submitted.status_code == 201, submitted.text
    await stuck(client, clock)
    await swept(client, clock, timedelta(minutes=1))

    read = await client.get(f"{TASK}/submissions/1")
    await sign_in_as(client, entered, 7)
    listed = await client.get(f"{TASK}/gradings")

    assert read.status_code == 200, read.text
    rows = [entry["grading"] for entry in listed.json()]
    assert [(row["attempt"], row["status"], row["automatic"]) for row in rows] == [
        (2, "dispatched", True),
        (1, "system_error", False),
    ]

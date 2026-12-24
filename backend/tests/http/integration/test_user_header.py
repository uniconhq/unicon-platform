"""A page says which user it was opened for with every request that changes
something, so once somebody else signs in in the same browser it changes
nothing as them.
"""

import httpx
import pytest

from tests.http.integration.conftest import CONTEST, ORIGIN, TASK, read, sign_in_as
from unicon.testing import FakeAdapters

QUESTION = {"idempotency_key": "one-press-of-the-button", "title": "Input", "body": "How long?"}


@pytest.mark.parametrize("opened_for", ["20", "", "carol", None])
async def test_a_page_opened_for_somebody_else_changes_nothing(
    client: httpx.AsyncClient, entered: FakeAdapters, opened_for: str | None
) -> None:
    await sign_in_as(client, entered, 8)
    assert client.headers.pop("X-Unicon-User") == "8"
    headers = ORIGIN if opened_for is None else ORIGIN | {"X-Unicon-User": opened_for}

    for method, path, body in (
        ("POST", f"{CONTEST}/contestants", {}),
        ("DELETE", f"{TASK}/marks/1", None),
        ("POST", "/api/v1/auth/logout", None),
    ):
        refused = await client.request(method, path, json=body, headers=headers)
        assert (refused.status_code, refused.json()["code"]) == (409, "user_changed"), path

    assert (await read(client, "/api/v1/me"))["user"]["id"] == 8
    assert (await read(client, f"{CONTEST}/contestants/mine"))["contestant"] is None


async def test_a_request_with_no_session_is_told_to_sign_in_whoever_the_page_was_opened_for(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    client.cookies.clear()

    refused = await client.post(f"{CONTEST}/questions", json=QUESTION, headers=ORIGIN)

    assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")

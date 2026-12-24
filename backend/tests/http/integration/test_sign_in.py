"""A sign-in through Forgejo lands the browser back on `next` with a session
cookie set, every way it can fail lands on the sign-in page with a code, the
cookie carries the flags it must, and one that no longer holds is cleared.
"""

import httpx

from tests.http.integration.conftest import ORIGIN, query_of, sign_in
from unicon.http.cookies import SESSION_COOKIE, SIGN_IN_COOKIE
from unicon.testing import FakeAdapters


async def test_a_sign_in_round_trip(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    started = await client.get("/api/v1/auth/login", params={"next": "/contests/1"})

    assert started.status_code == 302
    assert started.headers["location"].startswith("http://forgejo.test/login/oauth/authorize?")
    assert SIGN_IN_COOKIE in client.cookies

    landed = await client.get(fake.consent_redirect(started.headers["location"]))

    assert landed.status_code == 302
    assert landed.headers["location"] == "/contests/1"
    assert SESSION_COOKIE in client.cookies
    assert SIGN_IN_COOKIE not in client.cookies

    me = await client.get("/api/v1/me")

    assert me.status_code == 200
    assert me.json() == {
        "user": {
            "id": 7,
            "username": "ada",
            "name": "Ada Lovelace",
            "avatar_url": None,
            "email": "ada@example.test",
        },
        "roles": [],
        "degraded": False,
        "orgs": [],
        "contests": [],
        "tasks": [],
        "workflow_owners": ["ada"],
    }


async def test_a_callback_without_the_sign_in_cookie_is_refused(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    started = await client.get("/api/v1/auth/login")
    answer = fake.consent_redirect(started.headers["location"])
    client.cookies.clear()

    landed = await client.get(answer)

    assert landed.status_code == 302
    assert query_of(landed)["error"] == ["sign_in_invalid"]
    assert SESSION_COOKIE not in client.cookies


async def test_a_state_that_does_not_match_is_refused(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    started = await client.get("/api/v1/auth/login", params={"next": "/x"})
    answer = fake.consent_redirect(started.headers["location"])

    landed = await client.get(answer.replace("state=", "state=not-"))

    assert query_of(landed) == {"error": ["sign_in_invalid"], "next": ["/x"]}
    assert SESSION_COOKIE not in client.cookies


async def test_a_user_who_declines_lands_on_the_sign_in_page(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await client.get("/api/v1/auth/login")
    landed = await client.get("/api/v1/auth/callback", params={"error": "access_denied"})

    assert query_of(landed)["error"] == ["sign_in_denied"]


async def test_signing_out_ends_the_session(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    await sign_in(client, fake)

    signed_out = await client.post("/api/v1/auth/logout", headers=ORIGIN)

    assert signed_out.status_code == 204
    assert SESSION_COOKIE not in client.cookies
    assert (await client.get("/api/v1/me")).status_code == 401


async def test_signing_in_again_ends_the_previous_session(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await sign_in(client, fake)
    first = client.cookies[SESSION_COOKIE]
    await sign_in(client, fake)

    assert client.cookies[SESSION_COOKIE] != first
    listed = await client.get("/api/v1/me/sessions")
    assert len(listed.json()) == 1


async def test_the_register_url_follows_the_setting(client: httpx.AsyncClient) -> None:
    answer = await client.get("/api/v1/auth/register-url")
    assert answer.json() == {"url": "http://forgejo.test/user/sign_up"}


async def test_the_forgejo_url_is_answered_to_anyone(client: httpx.AsyncClient) -> None:
    answer = await client.get("/api/v1/auth/forgejo-url")
    assert answer.json() == {"url": "http://forgejo.test"}


async def test_the_session_cookie_is_httponly_lax_and_on_every_path(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    landed = await sign_in(client, fake)

    (header,) = [
        value
        for value in landed.headers.get_list("set-cookie")
        if value.startswith(f"{SESSION_COOKIE}=")
    ]
    flags = header.lower()
    assert "httponly" in flags
    assert "samesite=lax" in flags
    assert "path=/" in flags
    assert "secure" not in flags


async def test_a_forged_session_cookie_is_refused_and_cleared(client: httpx.AsyncClient) -> None:
    client.cookies.set(SESSION_COOKIE, "forged")

    refused = await client.get("/api/v1/me")

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"
    assert f"{SESSION_COOKIE}=" in refused.headers["set-cookie"]
    assert "max-age=0" in refused.headers["set-cookie"].lower()

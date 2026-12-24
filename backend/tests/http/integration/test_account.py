"""The account routes: identity with roles, the session list, and the two ways
to leave, with the services' refusals passed through.
"""

from dataclasses import replace
from datetime import timedelta

import httpx
from fastapi import FastAPI

from tests.http.integration.conftest import ORIGIN, sign_in, sign_in_as
from unicon.domain.roles import Role, Scope
from unicon.http.cookies import SESSION_COOKIE
from unicon.testing import AsUser, FakeAdapters, FakeClock, OrgId, Setup, name_places


async def test_me_lists_roles_at_every_scope(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme", "acme/spring", "acme/spring/sum")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    await fake.orgs.grant_role(7, Scope("acme", "spring", "sum"), Role.OBSERVER)
    await sign_in(client, fake)

    me = await client.get("/api/v1/me")

    assert me.json()["roles"] == [
        {"names": {"org": "acme", "contest": None, "task": None}, "role": "admin"},
        {
            "names": {"org": "acme", "contest": "spring", "task": "sum"},
            "role": "observer",
        },
    ]


async def test_a_forgejo_that_is_down_degrades_me(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await sign_in(client, fake)
    fake.unavailable = True

    me = await client.get("/api/v1/me")

    assert me.status_code == 200
    assert me.json()["user"]["username"] == "ada"
    assert me.json()["degraded"] is True


async def test_a_second_browser_shows_and_is_revoked_from_the_first(
    client: httpx.AsyncClient, fake: FakeAdapters, app: FastAPI
) -> None:
    await sign_in(client, fake)
    other = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app.test")
    async with other:
        await sign_in(other, fake)

        listed = (await client.get("/api/v1/me/sessions")).json()
        assert len(listed) == 2
        stranger = next(entry for entry in listed if not entry["current"])

        gone = await client.delete(f"/api/v1/me/sessions/{stranger['id']}", headers=ORIGIN)
        assert gone.status_code == 204
        assert (await other.get("/api/v1/me")).status_code == 401
        assert (await client.get("/api/v1/me")).status_code == 200


async def test_sign_out_everywhere_ends_this_session_too(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await sign_in(client, fake)

    gone = await client.delete("/api/v1/me/sessions", headers=ORIGIN)

    assert gone.status_code == 204
    assert SESSION_COOKIE not in client.cookies


async def test_deactivating_needs_a_fresh_sign_in(
    client: httpx.AsyncClient, fake: FakeAdapters, clock: FakeClock
) -> None:
    await sign_in(client, fake)
    clock.advance(timedelta(minutes=6))

    refused = await client.post("/api/v1/me/deactivate", headers=ORIGIN)

    assert refused.status_code == 403
    assert refused.json()["code"] == "fresh_sign_in_required"
    assert fake.users[7].active is True


async def test_deactivating_signs_out_and_turns_the_account_off(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await sign_in(client, fake)

    done = await client.post("/api/v1/me/deactivate", headers=ORIGIN)

    assert done.status_code == 204
    assert fake.users[7].active is False
    assert (await client.get("/api/v1/me")).status_code == 401


async def test_an_account_turned_off_at_forgejo_is_refused_like_one_turned_off_here(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    async def asked() -> tuple[httpx.Response, ...]:
        """After each is refused, their cookie is as a browser would keep it."""
        cookies = dict(client.cookies)
        answers = []
        for method, path, body in (
            ("GET", "/api/v1/live", None),
            ("GET", "/api/v1/orgs/acme", None),
            ("POST", "/api/v1/orgs", {"name": "bobs", "description": "Bob's"}),
            ("GET", "/api/v1/me", None),
        ):
            client.cookies.update(cookies)
            answers.append(await client.request(method, path, json=body, headers=ORIGIN))
        return tuple(answers)

    refused = {"code": "session_expired", "detail": "Your session has ended. Sign in again."}
    await sign_in_as(client, acme, 7)
    acme.users[7] = replace(acme.users[7], active=False)
    there = await asked()
    acme.users[7] = replace(acme.users[7], active=True)
    await sign_in_as(client, acme, 7)
    await client.post("/api/v1/me/deactivate", headers=ORIGIN)

    for answer in there + await asked():
        assert answer.status_code == 401, answer.text
        assert {key: answer.json()[key] for key in refused} == refused
    assert acme.calls_to("create_org") == []


async def test_a_delete_refusal_names_the_scopes(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    await sign_in(client, fake)

    refused = await client.delete("/api/v1/me", headers=ORIGIN)

    assert refused.status_code == 409
    assert refused.json()["code"] == "sole_admin"
    assert refused.json()["scopes"] == [{"kind": "org", "name": "acme"}]
    assert 7 in fake.users


async def test_a_delete_refusal_names_the_workflows_owned(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await fake.workflows.create_workflow(AsUser(7, fake.mint(7)), "ada", "classic", {})
    await sign_in(client, fake)

    refused = await client.delete("/api/v1/me", headers=ORIGIN)

    assert refused.json()["code"] == "workflow_owner"
    assert refused.json()["workflows"] == ["ada/classic"]


async def test_a_delete_removes_the_account(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    await sign_in(client, fake)

    gone = await client.delete("/api/v1/me", headers=ORIGIN)

    assert gone.status_code == 204
    assert 7 not in fake.users
    assert (await client.get("/api/v1/me")).status_code == 401

"""Creating an org makes it before the request answers, with the caller its
admin; anyone holding a role in the org reads what it says about itself and
only its admin changes it.
"""

import httpx
import pytest

from tests.http.integration.conftest import ACME, ORG, ORIGIN, sign_in
from unicon.domain.errors import Unavailable
from unicon.domain.roles import Role, Scope
from unicon.testing import FakeAdapters, OrgId, Setup, name_places

AS_MADE = {"display_name": None, "description": "Acme"}
"""What the org says when a test changes it, as the page read it."""


async def test_creating_an_org_makes_it_with_the_caller_its_admin(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await sign_in(client, fake)

    made = await client.post(
        "/api/v1/orgs", json={"name": "acme", "description": "Acme"}, headers=ORIGIN
    )

    assert made.status_code == 201
    assert made.json() == {"name": "acme"}
    assert "acme" in fake.state.orgs
    me = (await client.get("/api/v1/me")).json()
    assert {
        "names": {"org": "acme", "contest": None, "task": None},
        "role": "admin",
    } in me["roles"]


async def test_a_name_taken_is_a_conflict(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    await sign_in(client, fake)
    await client.post("/api/v1/orgs", json={"name": "acme"}, headers=ORIGIN)

    again = await client.post("/api/v1/orgs", json={"name": "acme"}, headers=ORIGIN)

    assert again.status_code == 409
    assert again.json()["code"] == "conflict"


async def test_a_name_unicon_refuses_is_invalid(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await sign_in(client, fake)

    refused = await client.post("/api/v1/orgs", json={"name": "Acme!"}, headers=ORIGIN)

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_name"


async def test_creating_needs_a_session(client: httpx.AsyncClient) -> None:
    refused = await client.post("/api/v1/orgs", json={"name": "acme"}, headers=ORIGIN)

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"


async def test_an_admin_changes_the_orgs_description(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.ADMIN)
    await sign_in(client, fake)

    changed = await client.patch(
        ORG,
        json={"description": "Acme contests", "display_name": "Acme Inc.", "seen": AS_MADE},
        headers=ORIGIN,
    )

    assert changed.status_code == 204
    org = fake.state.orgs["acme"]
    assert (org.description, org.display_name) == ("Acme contests", "Acme Inc.")
    read = await client.get(ORG)
    assert read.status_code == 200, read.text
    assert read.json() == {
        "display_name": "Acme Inc.",
        "description": "Acme contests",
        "may": {
            "edit": True,
            "create_contest": True,
            "see_people": True,
            "manage_people": True,
            "give_admin": True,
            "machines": True,
        },
    }


async def test_an_observer_of_the_org_reads_what_it_says_about_itself(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.OBSERVER)
    await sign_in(client, fake)

    read = await client.get(ORG)

    assert read.status_code == 200, read.text
    assert read.json() == {
        "display_name": None,
        "description": "Acme",
        "may": {
            "edit": False,
            "create_contest": False,
            "see_people": True,
            "manage_people": False,
            "give_admin": False,
            "machines": False,
        },
    }
    assert fake.calls_to("update_org") == []


async def test_a_role_anywhere_in_the_org_reads_what_it_says_and_none_reads_nothing(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.create_org(OrgId("globex"), description="Globex")
    await name_places(held_setup, "acme", "acme/spring", "globex")
    await fake.orgs.grant_role(7, Scope("acme", "spring"), Role.ADMIN)
    await sign_in(client, fake)

    admitted = await client.get(ORG)
    refused = await client.get("/api/v1/orgs/globex")
    client.cookies.clear()
    anonymous = await client.get(ORG)

    assert admitted.status_code == 200, admitted.text
    assert admitted.json()["description"] == "Acme"
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert (anonymous.status_code, anonymous.json()["code"]) == (401, "unauthenticated")


async def test_a_change_to_an_org_someone_changed_since_is_refused_with_what_it_is_now(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.ADMIN)
    await sign_in(client, fake)

    changed = await client.patch(
        ORG, json={"display_name": "ACME", "description": "Acme", "seen": AS_MADE}, headers=ORIGIN
    )
    stale = await client.patch(
        ORG, json={"display_name": "", "description": "Acme Corp", "seen": AS_MADE}, headers=ORIGIN
    )
    unseen = await client.patch(ORG, json={"description": "Acme Corp"}, headers=ORIGIN)

    assert changed.status_code == 204, changed.text
    assert (stale.status_code, stale.json()["code"]) == (409, "org_changed")
    assert stale.json()["now"] == {"display_name": "ACME", "description": "Acme"}
    assert unseen.status_code == 422
    assert fake.state.orgs["acme"].description == "Acme"


async def test_a_manager_may_not_change_the_org(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.MANAGER)
    await sign_in(client, fake)

    refused = await client.patch(
        ORG, json={"description": "Mine now", "seen": AS_MADE}, headers=ORIGIN
    )

    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"
    assert fake.state.orgs["acme"].description == "Acme"
    assert fake.calls_to("update_org") == []


async def test_a_failed_org_answers_with_the_refusal_and_leaves_the_name_free(
    client: httpx.AsyncClient,
    fake: FakeAdapters,
    held_setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def gone(*args: object, **kwargs: object) -> object:
        raise Unavailable("Forgejo went away")

    monkeypatch.setattr(fake.orgs, "grant_role", gone)
    await sign_in(client, fake)

    failed = await client.post("/api/v1/orgs", json={"name": "acme"}, headers=ORIGIN)

    assert failed.status_code == 503
    assert failed.json()["code"] == "forgejo_unavailable"
    assert "Forgejo went away" not in failed.text
    me = (await client.get("/api/v1/me")).json()
    assert all(held["names"]["org"] != "acme" for held in me["roles"])


@pytest.mark.parametrize("method", ["post", "patch"])
async def test_a_description_longer_than_255_characters_is_refused(
    client: httpx.AsyncClient, fake: FakeAdapters, method: str, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.ADMIN)
    await sign_in(client, fake)
    url, body = (
        ("/api/v1/orgs", {"name": "other"}) if method == "post" else (ORG, {"seen": AS_MADE})
    )

    refused = await client.request(
        method.upper(), url, json={**body, "description": "x" * 256}, headers=ORIGIN
    )
    kept = await client.request(
        method.upper(), url, json={**body, "description": "x" * 255}, headers=ORIGIN
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_error"
    assert kept.status_code in (201, 204)


async def test_a_display_name_longer_than_100_characters_is_refused_naming_the_limit(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.ADMIN)
    await sign_in(client, fake)

    refused = await client.patch(
        ORG,
        json={"description": "Acme", "display_name": "A" * 101, "seen": AS_MADE},
        headers=ORIGIN,
    )
    kept = await client.patch(
        ORG,
        json={"description": "Acme", "display_name": "A" * 100, "seen": AS_MADE},
        headers=ORIGIN,
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_name"
    assert "at most 100 characters" in refused.json()["detail"]
    assert kept.status_code == 204

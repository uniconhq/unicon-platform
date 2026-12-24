"""An org's admin adds a machine under a name and gets its command and
token, lists the org's machines, and removes one, through the routes; a
name Unicon refuses comes back with Unicon's reason."""

import httpx

from tests.http.integration.conftest import ACME, ORG, ORIGIN, sign_in
from unicon.domain.roles import Role
from unicon.testing import FakeAdapters, OrgId, Setup, name_places

MACHINES = f"{ORG}/machines"
LAB = "Lab PC 3 (RTX 4090)"


async def test_an_admin_adds_lists_and_removes_a_machine(
    client: httpx.AsyncClient, fake: FakeAdapters, held_setup: Setup
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await name_places(held_setup, "acme")
    await fake.orgs.grant_role(7, ACME, Role.ADMIN)
    await sign_in(client, fake)

    added = await client.post(MACHINES, json={"name": LAB}, headers=ORIGIN)
    assert added.status_code == 201, added.text
    body = added.json()
    assert body["name"] == LAB
    assert body["commands"]["standard"].startswith("docker run ")
    assert all(each.endswith("--owner org-acme") for each in body["commands"].values())
    assert body["token"]

    listed = await client.get(MACHINES)
    assert listed.json() == [
        {"id": body["id"], "name": LAB, "online": False}
        | dict.fromkeys(("spec", "problem", "kind", "update"))
    ]

    fake.ci.declare(body["id"], ["mem-1gb"])
    [unread] = (await client.get(MACHINES)).json()
    assert (unread["online"], unread["spec"]) == (True, None)
    assert unread["problem"].startswith("This machine's labels do not say what it has")
    assert unread["kind"] == "strict"

    fake.ci.declare(body["id"], ["standard", "outdated"])
    [outdated] = (await client.get(MACHINES)).json()
    assert outdated["kind"] == "standard"
    assert outdated["update"].startswith("docker rm -f unicon-grader\ndocker run -d ")

    again = await client.post(MACHINES, json={"name": LAB.upper()}, headers=ORIGIN)
    assert again.status_code == 409
    assert again.json()["detail"] == (
        f"There is already a machine called {LAB.upper()}. Choose another name."
    )
    empty = await client.post(MACHINES, json={"name": " "}, headers=ORIGIN)
    assert (empty.status_code, empty.json()["code"]) == (422, "invalid_name")

    removed = await client.delete(f"{MACHINES}/{body['id']}", headers=ORIGIN)
    assert removed.status_code == 204
    assert (await client.get(MACHINES)).json() == []
    gone = await client.delete(f"{MACHINES}/{body['id']}", headers=ORIGIN)
    assert gone.status_code == 404

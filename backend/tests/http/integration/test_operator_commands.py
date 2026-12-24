"""The operator's commands, run as `unicon ...` over the fake: an org
made whatever the setting says, an account whose first password is printed
once, a machine of the platform's own, whose line and token are printed once,
and the status of the site.
"""

import json

import httpx
import pytest

from tests.http.integration.conftest import ACME, ORG, ORIGIN, Command, sign_in_as
from unicon.domain.errors import Unavailable
from unicon.domain.roles import Role
from unicon.testing import FakeAdapters


async def test_create_org_makes_a_ready_org_its_admin_can_administer(
    unicon: Command,
    fake: FakeAdapters,
    client: httpx.AsyncClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = await unicon(["create-org", "acme", "--admin", "bob", "--description", "Acme"])

    assert code == 0
    assert capsys.readouterr().out == "Org acme made, with bob its admin.\n"
    org = fake.state.orgs["acme"]
    assert (org.description, org.labels != set()) == ("Acme", True)
    assert 8 in org.roles[(ACME, Role.ADMIN)]

    await sign_in_as(client, fake, 8)
    seen = (await client.get(ORG)).json()
    seen = {"display_name": seen["display_name"], "description": seen["description"]}
    changed = await client.patch(ORG, json={"description": "Ours", "seen": seen}, headers=ORIGIN)
    assert changed.status_code == 204


async def test_create_org_names_an_admin_forgejo_does_not_know(
    unicon: Command, fake: FakeAdapters, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await unicon(["create-org", "acme", "--admin", "nobody"])

    assert code == 1
    assert capsys.readouterr().err == "There is no user called 'nobody'.\n"
    assert "acme" not in fake.state.orgs


async def test_create_org_that_fails_halfway_is_refused_with_its_reason(
    unicon: Command,
    fake: FakeAdapters,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def gone(*args: object, **kwargs: object) -> object:
        raise Unavailable("Forgejo went away")

    monkeypatch.setattr(fake.orgs, "grant_role", gone)

    code = await unicon(["create-org", "acme", "--admin", "ada"])

    assert code == 1
    assert capsys.readouterr().err == (
        "A server Unicon relies on did not answer. Try again in a moment.\n"
    )


async def test_create_account_prints_the_first_password_once_and_the_account_signs_in(
    unicon: Command,
    fake: FakeAdapters,
    client: httpx.AsyncClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = await unicon(["create-account", "carol", "--email", "carol@example.test"])

    assert code == 0
    user = fake.state.user_named("carol")
    assert capsys.readouterr().out == (
        f"Account carol created, user id {user.id}.\n"
        f"First password: {fake.state.passwords[user.id]}\n"
        "It is shown only this once and must be changed at the first sign-in.\n"
    )
    (made,) = fake.calls_to("create_user")
    assert made.arguments["must_change_password"] is True

    await sign_in_as(client, fake, user.id)
    me = await client.get("/api/v1/me")
    assert (me.json()["user"]["username"], me.json()["roles"]) == ("carol", [])


async def test_create_org_refuses_a_description_over_255_characters_before_unicon(
    unicon: Command, fake: FakeAdapters, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await unicon(["create-org", "acme", "--admin", "ada", "--description", "x" * 256])

    assert code == 1
    assert capsys.readouterr().err == (
        "The description is longer than 255 characters, the most Forgejo takes.\n"
    )
    assert fake.calls == []


async def test_add_machine_prints_the_line_and_the_token_of_a_machine_of_ours(
    unicon: Command, fake: FakeAdapters, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await unicon(["add-machine", "Lab PC 3 (RTX 4090)"])

    assert code == 0
    made, line, token, once = capsys.readouterr().out.splitlines()
    assert made == "Machine Lab PC 3 (RTX 4090) made. Run this on it as root:"
    assert line.endswith("--owner ours")
    assert token.startswith("Token, which it asks for: ") and once == "It is shown only this once."


async def test_add_machine_refuses_a_name_unicon_refuses(
    unicon: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await unicon(["add-machine", " "])

    assert code == 1
    assert capsys.readouterr().err == "Give the machine a name.\n"


async def test_status_prints_the_machines_and_what_waits_as_json(
    unicon: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    await unicon(["add-machine", "Lab PC 1"])
    capsys.readouterr()

    code = await unicon(["status"])

    assert code == 0
    found = json.loads(capsys.readouterr().out)
    machine = {"name": "Lab PC 1", "org": None, "online": False, "outdated": False}
    assert found.pop("machines")[-1] == machine
    assert found == {"waiting": 0, "waiting_since": None, "overdue": 0}

"""The role routes list, grant, move and remove holders at a scope, and pass
Unicon's three refusals through with their codes.
"""

import httpx

from tests.http.integration.conftest import (
    ACME,
    CONTEST,
    ORG,
    ORIGIN,
    SPRING,
    SUM,
    TASK,
    sign_in,
    sign_in_as,
)
from unicon.domain.ids import ContestId
from unicon.domain.roles import Role, Scope
from unicon.testing import FakeAdapters, Setup, register_contestant

ORG_ROLES = f"{ORG}/roles"
CONTEST_ROLES = f"{CONTEST}/roles"
TASK_ROLES = f"{TASK}/roles"
ABILITIES = "/api/v1/roles/abilities"


def _held(fake: FakeAdapters, user_id: int) -> set[tuple[Scope, Role]]:
    return {held for held, members in fake.state.orgs["acme"].roles.items() if user_id in members}


async def test_the_holders_at_a_task_say_where_each_holds_their_role_and_who_the_caller_may_change(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await world.orgs.grant_role(8, SPRING, Role.MANAGER)
    await world.orgs.grant_role(20, SUM, Role.OBSERVER)
    await sign_in(client, world)

    listed = await client.get(TASK_ROLES)

    assert listed.status_code == 200
    assert listed.json() == [
        {
            "user": {"id": 7, "username": "ada", "name": "Ada Lovelace", "avatar_url": None},
            "role": "admin",
            "at_names": {"org": "acme", "contest": None, "task": None},
            "may_change": False,
        },
        {
            "user": {"id": 8, "username": "bob", "name": None, "avatar_url": None},
            "role": "manager",
            "at_names": {"org": "acme", "contest": "spring", "task": None},
            "may_change": False,
        },
        {
            "user": {
                "id": 20,
                "username": "carol",
                "name": "Carol",
                "avatar_url": "http://forgejo.test/avatars/carol",
            },
            "role": "observer",
            "at_names": {"org": "acme", "contest": "spring", "task": "sum"},
            "may_change": True,
        },
    ]


async def test_an_admin_grants_moves_and_removes_a_holder(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await sign_in(client, world)

    granted = await client.post(
        CONTEST_ROLES, json={"username": "carol", "role": "observer"}, headers=ORIGIN
    )
    assert granted.status_code == 204
    assert _held(world, 20) == {(SPRING, Role.OBSERVER)}

    promoted = await client.post(
        CONTEST_ROLES, json={"username": "carol", "role": "admin"}, headers=ORIGIN
    )
    assert promoted.status_code == 204
    assert _held(world, 20) == {(SPRING, Role.ADMIN)}

    removed = await client.delete(f"{CONTEST_ROLES}/20", headers=ORIGIN)
    assert removed.status_code == 204
    assert _held(world, 20) == set()


async def test_a_manager_granting_admin_is_refused(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await world.orgs.grant_role(8, SPRING, Role.MANAGER)
    await sign_in_as(client, world, 8)

    refused = await client.post(
        CONTEST_ROLES, json={"username": "carol", "role": "admin"}, headers=ORIGIN
    )

    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"
    assert refused.json()["detail"] == "Only an admin of acme/spring can grant admin there."
    assert _held(world, 20) == set()


async def test_removing_the_last_admin_is_refused_naming_the_scope(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await sign_in(client, world)

    refused = await client.delete(f"{ORG_ROLES}/7", headers=ORIGIN)

    assert refused.status_code == 409
    assert refused.json()["code"] == "sole_admin"
    assert refused.json()["scopes"] == [{"kind": "org", "name": "acme"}]
    assert _held(world, 7) == {(ACME, Role.ADMIN)}


async def test_a_contestant_is_given_no_role_in_their_contest(
    client: httpx.AsyncClient, world: FakeAdapters, held_setup: Setup
) -> None:
    await register_contestant(held_setup, ContestId("acme/spring"), 8)
    await sign_in(client, world)

    refused = await client.post(
        TASK_ROLES, json={"username": "bob", "role": "observer"}, headers=ORIGIN
    )

    assert refused.status_code == 409
    assert refused.json()["code"] == "contestant_conflict"
    assert refused.json()["contests"] == ["acme/spring"]
    assert _held(world, 8) == set()


async def test_a_user_forgejo_does_not_know_is_not_found(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await sign_in(client, world)

    refused = await client.post(
        ORG_ROLES, json={"username": "nobody", "role": "observer"}, headers=ORIGIN
    )

    assert refused.status_code == 404
    assert refused.json()["code"] == "not_found"


async def test_a_role_that_does_not_exist_is_a_validation_error(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await sign_in(client, world)

    refused = await client.post(
        ORG_ROLES, json={"username": "carol", "role": "owner"}, headers=ORIGIN
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_error"


async def test_anyone_signed_in_reads_what_each_role_does_at_each_kind_of_place(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    acme.add_user(9, "carol")
    await sign_in_as(client, acme, 9)

    answer = await client.get(ABILITIES)
    client.cookies.clear()
    refused = await client.get(ABILITIES)

    assert answer.status_code == 200, answer.text
    told = answer.json()
    assert set(told) == {"org", "contest", "task"}
    assert [(role, told["task"][role]["below"]) for role in told["task"]] == [
        ("observer", None),
        ("manager", "observer"),
        ("admin", "manager"),
    ]
    assert "Make contests." in told["org"]["manager"]["adds"]
    assert refused.status_code == 401

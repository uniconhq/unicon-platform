"""Undoing a create that failed, against the real Forgejo: the removals the undo
uses, then the whole thing over a `Setup`. Everything made is removed afterwards.
"""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.live.conftest import (
    LIVE,
    credential_of,
    delete_org,
    delete_user,
    make_user,
    starter_files,
)
from unicon.adapters.git_host.forgejo import ForgejoGitHost
from unicon.domain.definitions import starter_contest
from unicon.domain.errors import Rejected
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, OrgId, TaskId
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.runtime.setup import Setup
from unicon.services import access, contests, orgs, sessions, tasks

pytestmark = LIVE

ROLES = ("admin", "manager", "observer")


@pytest.fixture
def org(admin: httpx.Client, stamp: str) -> Iterator[str]:
    name = f"live-undo-{stamp}"
    yield name
    delete_org(admin, name)


@pytest.fixture
def person(admin: httpx.Client, stamp: str) -> Iterator[dict[str, Any]]:
    made = make_user(admin, f"live-undoer-{stamp}")
    yield made
    delete_user(admin, made["login"])


def _team_names(admin: httpx.Client, org: str) -> set[str]:
    teams = admin.get(f"/api/v1/orgs/{org}/teams", params={"limit": 50}).json()
    return {str(team["name"]) for team in teams}


async def test_an_org_is_removed_with_its_teams(
    git_host: ForgejoGitHost, admin: httpx.Client, org: str, person: dict[str, Any]
) -> None:
    await git_host.orgs.create_org(OrgId(org), description="Live undo")
    await git_host.orgs.create_roles(OrgId(org))
    await git_host.orgs.create_thread_labels(OrgId(org))
    await git_host.orgs.grant_role(int(person["id"]), Scope(org), Role.ADMIN)

    await git_host.orgs.delete_org(OrgId(org))
    await git_host.orgs.delete_org(OrgId(org))
    await git_host.orgs.delete_org(OrgId(str(person["login"])))

    assert admin.get(f"/api/v1/orgs/{org}").status_code == 404
    assert admin.get(f"/api/v1/users/{person['login']}").status_code == 200
    teams = admin.get("/api/v1/user/teams", params={"sudo": person["login"]}).json()
    assert all(team["organization"]["username"] != org for team in teams)


async def test_a_task_and_a_contest_are_removed_with_their_own_teams(
    git_host: ForgejoGitHost, admin: httpx.Client, org: str
) -> None:
    await git_host.orgs.create_org(OrgId(org), description="Live undo")
    await git_host.orgs.create_roles(OrgId(org))
    contest = await git_host.content.create_contest(
        OrgId(org), "spring", {"contest.yaml": starter_contest("Spring", datetime.now(UTC))}
    )
    await git_host.content.secure(contest)
    task = await git_host.content.create_task(contest, "sum", starter_files("Sum"))
    await git_host.content.secure(task)
    contest_teams = {f"{org}.spring-{role}" for role in ROLES}
    task_teams = {f"{org}.spring.sum-{role}" for role in ROLES}
    assert _team_names(admin, org) >= contest_teams | task_teams

    with pytest.raises(Rejected):
        await git_host.orgs.delete_org(OrgId(org))
    await git_host.content.delete_place(task)
    await git_host.content.delete_place(task)

    assert admin.get(f"/api/v1/repos/{org}/spring.sum.task").status_code == 404
    assert _team_names(admin, org) & task_teams == set()
    assert _team_names(admin, org) >= contest_teams
    assert await git_host.content.exists(contest) is True

    await git_host.content.delete_place(contest)

    assert admin.get(f"/api/v1/repos/{org}/spring.contest").status_code == 404
    assert _team_names(admin, org) & contest_teams == set()
    await git_host.orgs.delete_org(OrgId(org))
    assert admin.get(f"/api/v1/orgs/{org}").status_code == 404


@pytest.fixture
def made_org(admin: httpx.Client, stamp: str) -> Iterator[str]:
    """The org's name for one test over a setup; whatever is left under it
    is removed afterwards.
    """
    name = f"live-undone-{stamp}-{secrets.token_hex(2)}"
    yield name
    delete_org(admin, name)


async def _signed_in(setup: Setup, admin: httpx.Client, person: dict[str, Any]) -> Session:
    async with setup.unit_of_work() as ctx:
        return await sessions.create(
            ctx,
            user=await ctx.adapters.identity.find_user(int(person["id"])),
            credential=credential_of(admin, str(person["login"])),
            ip=None,
            user_agent=None,
        )


async def _refuse(self: AsyncSession) -> None:
    raise RuntimeError("the database went away at commit")


async def test_an_org_whose_commit_fails_leaves_nothing_at_the_git_host(
    live_setup: Setup,
    admin: httpx.Client,
    made_org: str,
    person: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await _signed_in(live_setup, admin, person)

    monkeypatch.setattr(AsyncSession, "commit", _refuse)
    with pytest.raises(RuntimeError, match="went away at commit"):
        await orgs.create(live_setup, session, OrgId(made_org), description="Live undo")
    monkeypatch.undo()

    assert admin.get(f"/api/v1/orgs/{made_org}").status_code == 404

    made = await orgs.create(live_setup, session, OrgId(made_org), description="Live undo")
    assert made.name == made_org


async def test_a_task_whose_commit_fails_leaves_no_place_or_team(
    live_setup: Setup,
    admin: httpx.Client,
    made_org: str,
    person: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await _signed_in(live_setup, admin, person)
    await orgs.create(live_setup, session, OrgId(made_org), description="Live undo")
    organiser = await access.organiser(live_setup, session, Scope(made_org), Role.MANAGER)
    await contests.create(live_setup, organiser, OrgId(made_org), "spring")
    contest = ContestId(f"{made_org}/spring")
    before = await live_setup.adapters.content.read_file(PLATFORM, contest, "contest.yaml")

    monkeypatch.setattr(AsyncSession, "commit", _refuse)
    with pytest.raises(RuntimeError, match="went away at commit"):
        await tasks.create(live_setup, organiser, contest, "sum")
    monkeypatch.undo()

    assert admin.get(f"/api/v1/repos/{made_org}/spring.sum.task").status_code == 404
    assert _team_names(admin, made_org) & {f"{made_org}.spring.sum-{role}" for role in ROLES} == (
        set()
    )
    after = await live_setup.adapters.content.read_file(PLATFORM, contest, "contest.yaml")
    assert after.content == before.content

    made = await tasks.create(live_setup, organiser, contest, "sum")
    assert made.id == TaskId(f"{made_org}/spring/sum")

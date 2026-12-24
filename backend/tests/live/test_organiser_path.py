"""The organiser's and the contestant's whole path against the real Forgejo,
over a `Setup` built on `ForgejoGitHost`, the fake CI and the test Postgres.
Everything made at Forgejo is removed afterwards.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tests.live.conftest import (
    LIVE,
    credential_of,
    delete_org,
    delete_user,
    make_user,
)
from tests.services.conftest import checked
from unicon.domain.content import Edit
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, OrgId, TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.registration import Status
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.yaml_models import path_text
from unicon.runtime.setup import Setup
from unicon.services import (
    access,
    contest_home,
    contestants,
    contests,
    files,
    landing,
    orgs,
    release,
    sessions,
    tasks,
)
from unicon.services.tasks.save import Draft, Preparing, prepare
from unicon.testing import CLASSIC, classic_task, request_text, save_task

pytestmark = LIVE


@pytest.fixture
def org(admin: httpx.Client, stamp: str) -> Iterator[str]:
    """The org's name; everything the test makes under it is removed
    afterwards.
    """
    name = f"live-path-{stamp}"
    yield name
    delete_org(admin, name)


@pytest.fixture
def person(admin: httpx.Client, stamp: str) -> Iterator[dict[str, Any]]:
    made = make_user(admin, f"live-organiser-{stamp}")
    yield made
    delete_user(admin, made["login"])


@pytest.fixture
def contestant_account(admin: httpx.Client, stamp: str) -> Iterator[dict[str, Any]]:
    made = make_user(admin, f"live-contestant-{stamp}")
    yield made
    delete_user(admin, made["login"])


async def _signed_in(setup: Setup, admin: httpx.Client, person: dict[str, Any]) -> Session:
    async with setup.unit_of_work() as ctx:
        return await sessions.create(
            ctx,
            user=await ctx.adapters.identity.find_user(int(person["id"])),
            credential=credential_of(admin, str(person["login"])),
            ip=None,
            user_agent=None,
        )


def _running(title: str) -> bytes:
    """A published contest for everyone that started an hour ago and ends in
    two, listing the task sum.
    """
    now = datetime.now(UTC).replace(microsecond=0)
    start, end = (now - timedelta(hours=1)).isoformat(), (now + timedelta(hours=2)).isoformat()
    return (
        f"name: {title}\nstart: {start}\nend: {end}\nstate: published\nvisibility: everyone\n"
        "tasks:\n  - id: sum\n"
    ).encode()


def _permission(admin: httpx.Client, org: str, repo: str, login: str) -> str:
    found = admin.get(f"/api/v1/repos/{org}/{repo}/collaborators/{login}/permission")
    assert found.status_code == 200, found.text
    return str(found.json()["permission"])


async def test_an_organiser_makes_an_org_a_contest_and_a_task_and_a_save_publishes(
    live_setup: Setup,
    admin: httpx.Client,
    org: str,
    person: dict[str, Any],
    contestant_account: dict[str, Any],
) -> None:
    session = await _signed_in(live_setup, admin, person)

    await orgs.create(live_setup, session, OrgId(org), description="Live organiser path")

    organiser = await access.organiser(live_setup, session, Scope(org), Role.MANAGER)
    await contests.create(live_setup, organiser, OrgId(org), "spring", title="Spring")
    contest = ContestId(f"{org}/spring")
    await tasks.create(live_setup, organiser, contest, "sum", title="Sum of Two")
    task = TaskId(f"{org}/spring/sum")
    assert await tasks.list_tasks(live_setup, organiser, contest) == (
        tasks.ListedTask(task, "sum", may_manage=True),
    )

    # A new task holds its title alone; its organiser picks the workflow,
    # here a copy of the classic one in the org.
    workflow = await live_setup.adapters.workflows.create_workflow(
        PLATFORM, org, "classic", CLASSIC
    )
    await live_setup.adapters.workflows.create_workflow_version(PLATFORM, workflow, "v6")
    head = await live_setup.adapters.content.list_files(PLATFORM, task)
    request, given = classic_task("Sum of Two")
    request["workflow"] = f"{org}/classic@v6"
    # A contest opens only with every task's statement written.
    saved = await save_task(
        live_setup,
        organiser,
        task,
        {
            "task.yaml": Edit(request_text(request), head.tokens["task.yaml"]),
            "statement.md": Edit(b"Add two numbers.\n", head.tokens["statement.md"]),
            "1.in": Edit(given["1.in"]),
            "1.ans": Edit(given["1.ans"]),
        },
    )

    # The first save locks the task's toolchains, so it publishes once they
    # are prepared, in the background.
    assert isinstance(saved, Preparing)
    await live_setup.settle()
    prepared = await prepare.read(live_setup, organiser, task)
    assert prepared is not None
    assert prepared.status == "ready", prepared
    assert prepared.result is not None
    assert (prepared.result["number"], prepared.result["grading_changed"]) == (1, False)
    repo = f"/api/v1/repos/{org}/spring.sum.task"
    tags = {tag["name"]: tag for tag in admin.get(f"{repo}/tags").json()}
    assert set(tags) == {"published/1"}
    # The save commits the organiser's files and Unicon's built from them,
    # the preparation the lock and the save's file built again with it, each
    # as the organiser, and the publication tags the latter.
    built = [".forgejo/workflows/grade.yml", ".forgejo/workflows/save.yml"]
    prepared_at = admin.get(f"{repo}/git/commits/{tags['published/1']['commit']['sha']}").json()
    (parent,) = prepared_at["parents"]
    commits = [prepared_at, admin.get(f"{repo}/git/commits/{parent['sha']}").json()]
    assert [commit["author"]["login"] for commit in commits] == [person["login"]] * 2
    assert [sorted(entry["filename"] for entry in commit["files"]) for commit in commits] == [
        [".forgejo/workflows/save.yml", "lock.json"],
        [*built, "1.ans", "1.in", "statement.md", "task.yaml"],
    ]
    assert commits[-1]["sha"] == saved.version

    head = await live_setup.adapters.content.list_files(PLATFORM, task)
    request["workflow"] = f"{org}/classic@v9"
    broken = await save_task(
        live_setup,
        organiser,
        task,
        {"task.yaml": Edit(request_text(request), head.tokens["task.yaml"])},
    )

    assert isinstance(broken, Draft)
    assert [path_text(error["path"]) for error in broken.errors] == ["workflow"]
    assert {tag["name"] for tag in admin.get(f"{repo}/tags").json()} == {"published/1"}
    state = await tasks.state(live_setup, organiser, task)
    assert (state.draft, state.errors) == (True, broken.errors)
    assert state.latest is not None
    assert state.latest.number == 1

    # The CI here is the fake, so no pipeline ends the save's checks.
    await checked(live_setup, task)
    settings = await files.read(live_setup, organiser, contest, "contest.yaml")
    await files.write(
        live_setup, organiser, contest, "contest.yaml", _running("Spring"), settings.token
    )
    contestant = await _signed_in(live_setup, admin, contestant_account)
    registered = await contestants.register(
        live_setup, await release.seen(live_setup, contestant, contest)
    )
    assert registered.status is Status.PENDING
    approved = await contestants.approve(live_setup, organiser, contest, registered.id)
    assert approved.status is Status.APPROVED

    login, owner = str(contestant_account["login"]), ContestantOwner(registered.id).segment
    place = f"spring.sum.{owner}.sub"
    assert admin.get(f"/api/v1/repos/{org}/{place}").status_code == 404
    workspace = live_setup.adapters.workspaces.workspace_of(contest, ContestantOwner(registered.id))
    await live_setup.adapters.workspaces.open_submission_place(
        workspace, task, [int(contestant_account["id"])]
    )
    assert _permission(admin, org, place, login) == "write"
    mine = (await contestants.mine(live_setup, contestant, contest)).contestant
    assert mine is not None and mine.status is Status.APPROVED
    home = await contest_home.home(live_setup, await release.seen(live_setup, contestant, contest))
    assert [entry.task for entry in home.tasks] == [task]
    page = await contest_home.task(
        live_setup, await release.seen_task(live_setup, contestant, task)
    )
    public = await landing.statement(live_setup, task)
    assert page.statement == public.statement
    assert page.submissions.max == 50
    assert [field.id for field in page.inputs] == ["code", "language"]

    removed = await contestants.remove(live_setup, organiser, contest, registered.id)
    assert removed.status is Status.REMOVED
    assert _permission(admin, org, place, login) == "none"

"""Workflows through the Forgejo implementation against a real Forgejo.
Forgejo lets nobody but the platform create a repository, so a workflow is
made as the platform: a person's own under their name, and an org's in the org.
"""

import asyncio
import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest

from tests.live.conftest import (
    LIVE,
    PASSWORD,
    URL,
    as_person,
    delete_org,
    delete_user,
    git,
    make_user,
    platform_account,
)
from unicon.adapters.git_host.forgejo import ForgejoGitHost
from unicon.domain.errors import Conflict, Forbidden, NotFound
from unicon.domain.identity import AsUser
from unicon.domain.ids import OrgId
from unicon.domain.roles import Role, Scope
from unicon.port.uploads import WorkflowPlace

pytestmark = LIVE

DEFINITION = {"workflow.yaml": b"steps: []\n"}
TOPIC = "unicon-workflow"


@pytest.fixture(scope="module")
def org(admin: httpx.Client, stamp: str) -> Iterator[str]:
    name = f"live-flows-{stamp}"
    yield name
    delete_org(admin, name)


@pytest.fixture(scope="module")
def people(admin: httpx.Client, stamp: str) -> Iterator[dict[str, dict[str, Any]]]:
    """An ordinary person, the org's manager and observer, and a stranger to
    both.
    """
    made = {
        role: make_user(admin, f"live-{role}-{stamp}")
        for role in ("author", "manager", "observer", "stranger")
    }
    yield made
    for person in made.values():
        delete_user(admin, person["login"])


@pytest.fixture(scope="module")
def acting(admin: httpx.Client, people: dict[str, dict[str, Any]]) -> dict[str, AsUser]:
    return {role: as_person(admin, person) for role, person in people.items()}


async def _org_with_roles(
    git_host: ForgejoGitHost, org: str, people: dict[str, dict[str, Any]]
) -> None:
    with contextlib.suppress(Conflict):
        await git_host.orgs.create_org(OrgId(org), description="Live workflows")
    await git_host.orgs.create_roles(OrgId(org))
    await git_host.orgs.grant_role(int(people["manager"]["id"]), Scope(org), Role.MANAGER)
    await git_host.orgs.grant_role(int(people["observer"]["id"]), Scope(org), Role.OBSERVER)


def _repo(admin: httpx.Client, owner: str, name: str) -> dict[str, Any]:
    found = admin.get(f"/api/v1/repos/{owner}/{name}.workflow")
    assert found.status_code == 200, found.text
    record: dict[str, Any] = found.json()
    return record


def _made_as_asked(admin: httpx.Client, owner: str, name: str, author: str) -> None:
    """The repository carries the workflow mark, is public, its every branch
    is pushed to by the platform alone (the owner's own push is refused in
    `test_the_owner_of_a_workflow_neither_pushes_to_it_nor_moves_its_tags`),
    every tag is the platform's, Actions is off as the host makes every
    repo, and its first commit names the person as author.
    """
    path = f"/api/v1/repos/{owner}/{name}.workflow"
    assert TOPIC in admin.get(f"{path}/topics").json()["topics"]
    record = _repo(admin, owner, name)
    assert (record["private"], record["has_actions"]) == (False, False)
    (rule,) = admin.get(f"{path}/branch_protections").json()
    assert (rule["rule_name"], rule["enable_push_whitelist"], rule["apply_to_admins"]) == (
        "**",
        True,
        True,
    )
    # Forgejo names only the repository's readers in these lists, so the
    # platform, a site admin and no collaborator, is left out of a person's.
    assert set(rule["push_whitelist_usernames"]) <= {platform_account(admin)}
    (tags,) = admin.get(f"{path}/tag_protections").json()
    assert tags["name_pattern"] == "*"
    assert set(tags["whitelist_usernames"]) <= {platform_account(admin)}
    (first,) = admin.get(f"{path}/commits", params={"sha": "main"}).json()
    assert first["author"]["login"] == author


async def test_a_person_makes_their_own_workflow_that_anyone_reads_and_only_they_version(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    author, stranger = people["author"]["login"], acting["stranger"]
    workflow = await git_host.workflows.create_workflow(acting["author"], author, "own", DEFINITION)
    await git_host.content.secure(WorkflowPlace(workflow))
    await git_host.workflows.create_workflow_version(acting["author"], workflow, "v1")

    assert _repo(admin, author, "own")["owner"]["login"] == author
    _made_as_asked(admin, author, "own", author)
    owned = await git_host.workflows.workflows_owned_by(int(people["author"]["id"]))
    assert [entry.id for entry in owned] == [workflow]
    read = await git_host.workflows.read_workflow_file(stranger, workflow, "v1", "workflow.yaml")
    assert read.content == DEFINITION["workflow.yaml"]
    with pytest.raises(Forbidden):
        await git_host.workflows.create_workflow_version(stranger, workflow, "v2")
    found = await git_host.workflows.search_public_workflows("own")
    assert workflow in [entry.id for entry in found]


async def test_the_owner_of_a_workflow_neither_pushes_to_it_nor_moves_its_tags(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
    tmp_path: Path,
) -> None:
    """The owner is the repository's admin at Forgejo, and still the branch
    and every tag are the platform's.
    """
    assert URL
    author = people["author"]["login"]
    workflow = await git_host.workflows.create_workflow(
        acting["author"], author, "held", DEFINITION
    )
    await git_host.content.secure(WorkflowPlace(workflow))
    await git_host.workflows.create_workflow_version(acting["author"], workflow, "v1")
    as_owner = {"Authorization": f"token {acting['author'].credential.access}"}
    tags = f"{admin.base_url}/api/v1/repos/{author}/held.workflow/tags"

    made = httpx.post(tags, headers=as_owner, json={"tag_name": "v2"}, timeout=30)
    assert made.status_code in (403, 405, 422), made.text
    dropped = httpx.delete(f"{tags}/v1", headers=as_owner, timeout=30)
    assert dropped.status_code in (403, 405, 422), dropped.text

    login = quote(author, safe="")
    remote = (
        f"{URL.rstrip('/').replace('://', f'://{login}:{PASSWORD}@', 1)}/{author}/held.workflow.git"
    )
    clone = tmp_path / "clone"
    cloned = git("clone", remote, str(clone), cwd=tmp_path)
    assert cloned.returncode == 0, cloned.stderr.replace(PASSWORD, "***")
    (clone / "workflow.yaml").write_text("steps: [mine]\n")
    who = ("-c", "user.name=Owner", "-c", "user.email=owner@example.com")
    assert git(*who, "commit", "-am", "Pushed", cwd=clone).returncode == 0
    pushed = git("push", "origin", "main", cwd=clone)
    assert pushed.returncode != 0, pushed.stdout
    assert git("tag", "-f", "v1", cwd=clone).returncode == 0
    moved = git("push", "--force", "origin", "v1", cwd=clone)
    assert moved.returncode != 0, moved.stdout
    # Nor to another branch, one with a slash, or a new tag on their own commit.
    for ref in ("HEAD:refs/heads/mine", "HEAD:refs/heads/mine/x"):
        branched = git("push", "origin", ref, cwd=clone)
        assert branched.returncode != 0, branched.stdout
    assert git("tag", "evil", cwd=clone).returncode == 0
    own_tag = git("push", "origin", "evil", cwd=clone)
    assert own_tag.returncode != 0, own_tag.stdout

    first = await git_host.workflows.read_workflow_file(
        acting["author"], workflow, "v1", "workflow.yaml"
    )
    assert first.content == DEFINITION["workflow.yaml"]
    _, draft = await git_host.workflows.read_workflow_draft(
        acting["author"], workflow, "workflow.yaml"
    )
    assert draft.content == DEFINITION["workflow.yaml"]


async def test_an_org_manager_makes_a_workflow_that_anyone_reads_and_only_its_writers_version(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    org: str,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    await _org_with_roles(git_host, org, people)
    manager, observer, stranger = acting["manager"], acting["observer"], acting["stranger"]

    workflow = await git_host.workflows.create_workflow(manager, org, "grading", DEFINITION)
    await git_host.content.secure(WorkflowPlace(workflow))
    await git_host.workflows.create_workflow_version(manager, workflow, "v1")

    assert _repo(admin, org, "grading")["owner"]["login"] == org
    _made_as_asked(admin, org, "grading", people["manager"]["login"])
    for reader in (observer, stranger):
        read = await git_host.workflows.read_workflow_file(reader, workflow, "v1", "workflow.yaml")
        assert read.content == DEFINITION["workflow.yaml"]
    with pytest.raises(Forbidden):
        await git_host.workflows.create_workflow_version(observer, workflow, "v2")


async def test_a_person_copies_a_public_workflow_into_their_own_name(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    org: str,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    await _org_with_roles(git_host, org, people)
    source = await git_host.workflows.create_workflow(acting["manager"], org, "shared", DEFINITION)
    await git_host.workflows.create_workflow_version(acting["manager"], source, "v1")
    stranger = people["stranger"]["login"]

    copied = await git_host.workflows.copy_workflow(
        acting["stranger"], source, "v1", stranger, "kept"
    )
    await git_host.content.secure(WorkflowPlace(copied))

    _, read = await git_host.workflows.read_workflow_draft(
        acting["stranger"], copied, "workflow.yaml"
    )
    assert read.content == DEFINITION["workflow.yaml"]
    _made_as_asked(admin, stranger, "kept", stranger)
    await git_host.workflows.star_workflow(acting["stranger"], source)
    found = await git_host.workflows.search_public_workflows("shared")
    assert next(entry for entry in found if entry.id == source).stars == 1


async def test_a_person_edits_the_draft_with_its_token_and_versions_a_commit_of_it(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    author = people["author"]["login"]
    workflow = await git_host.workflows.create_workflow(
        acting["author"], author, "drafted", DEFINITION
    )

    head, draft = await git_host.workflows.read_workflow_draft(
        acting["author"], workflow, "workflow.yaml"
    )
    assert draft.content == DEFINITION["workflow.yaml"]
    written = await git_host.workflows.write_workflow_file(
        acting["author"],
        workflow,
        "workflow.yaml",
        b"steps: [one]\n",
        expected=draft.token,
        message="Edit workflow.yaml",
    )
    assert written.content == b"steps: [one]\n"
    assert written.token != draft.token
    with pytest.raises(Conflict):
        await git_host.workflows.write_workflow_file(
            acting["author"],
            workflow,
            "workflow.yaml",
            b"steps: [two]\n",
            expected=draft.token,
            message="Edit workflow.yaml",
        )
    with pytest.raises((Forbidden, NotFound)):
        await git_host.workflows.write_workflow_file(
            acting["stranger"],
            workflow,
            "workflow.yaml",
            b"steps: [two]\n",
            expected=written.token,
            message="Edit workflow.yaml",
        )

    await git_host.workflows.create_workflow_version(acting["author"], workflow, "v1", at=head)
    first = await git_host.workflows.read_workflow_file(
        acting["author"], workflow, "v1", "workflow.yaml"
    )
    assert first.content == DEFINITION["workflow.yaml"]
    commits = admin.get(f"/api/v1/repos/{author}/drafted.workflow/commits", params={"sha": "main"})
    assert commits.json()[0]["author"]["login"] == author


async def test_a_workflow_is_described_to_anyone_and_listed_for_its_own(
    git_host: ForgejoGitHost,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    author = people["author"]["login"]
    workflow = await git_host.workflows.create_workflow(
        acting["author"], author, "described", DEFINITION
    )
    await git_host.workflows.create_workflow_version(acting["author"], workflow, "v1")

    described = await git_host.workflows.describe_workflow(acting["stranger"], workflow)
    assert described.versions == ("v1",)
    readable = await git_host.workflows.workflows_readable_by(acting["stranger"])
    assert workflow not in [entry.id for entry in readable]
    readable = await git_host.workflows.workflows_readable_by(acting["author"])
    assert workflow in [entry.id for entry in readable]


async def test_a_version_is_a_tag_and_never_a_branch(
    git_host: ForgejoGitHost,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    author = people["author"]["login"]
    workflow = await git_host.workflows.create_workflow(
        acting["author"], author, "tagged", DEFINITION
    )
    await git_host.workflows.create_workflow_version(acting["author"], workflow, "v1")

    with pytest.raises(NotFound):
        await git_host.workflows.read_workflow_file(
            acting["stranger"], workflow, "main", "workflow.yaml"
        )
    with pytest.raises(NotFound):
        await git_host.workflows.copy_workflow(
            acting["stranger"], workflow, "main", people["stranger"]["login"], "drafted"
        )
    read = await git_host.workflows.read_workflow_file(
        acting["stranger"], workflow, "v1", "workflow.yaml"
    )
    assert read.content == DEFINITION["workflow.yaml"]


async def test_the_workflows_one_reaches_are_ones_own_and_ones_orgs(
    git_host: ForgejoGitHost,
    org: str,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    await _org_with_roles(git_host, org, people)
    observer = people["observer"]["login"]
    own = await git_host.workflows.create_workflow(acting["observer"], observer, "mine", DEFINITION)
    orgs = await git_host.workflows.create_workflow(acting["manager"], org, "reached", DEFINITION)
    elsewhere = await git_host.workflows.create_workflow(
        acting["author"], people["author"]["login"], "elsewhere", DEFINITION
    )

    reached = {
        entry.id for entry in await git_host.workflows.workflows_readable_by(acting["observer"])
    }

    assert {own, orgs} <= reached
    assert elsewhere not in reached


async def test_a_repository_without_the_workflow_mark_is_no_workflow(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    author = people["author"]["login"]
    workflow = await git_host.workflows.create_workflow(
        acting["author"], author, "unmarked", DEFINITION
    )
    await git_host.workflows.create_workflow_version(acting["author"], workflow, "v1")
    removed = admin.delete(f"/api/v1/repos/{author}/unmarked.workflow/topics/{TOPIC}")
    assert removed.status_code == 204, removed.text

    with pytest.raises(NotFound):
        await git_host.workflows.describe_workflow(acting["author"], workflow)
    with pytest.raises(NotFound):
        await git_host.workflows.read_workflow_file(
            acting["author"], workflow, "v1", "workflow.yaml"
        )
    with pytest.raises(NotFound):
        await git_host.workflows.create_workflow_version(acting["author"], workflow, "v2")
    with pytest.raises(NotFound):
        await git_host.workflows.copy_workflow(acting["author"], workflow, "v1", author, "copied")
    reached = await git_host.workflows.workflows_readable_by(acting["author"])
    assert workflow not in [entry.id for entry in reached]

    with pytest.raises(Conflict):
        await git_host.workflows.create_workflow(acting["author"], author, "unmarked", DEFINITION)
    assert (await git_host.workflows.describe_workflow(acting["author"], workflow)).id == workflow


async def test_of_two_creates_filling_one_empty_repository_exactly_one_makes_it(
    git_host: ForgejoGitHost,
    admin: httpx.Client,
    people: dict[str, dict[str, Any]],
    acting: dict[str, AsUser],
) -> None:
    """Two makers of one name, both after the repository is made and before
    its first commit: one fills it, and the other is refused, not let write
    over the first.
    """
    author = people["author"]["login"]
    made = admin.post(
        f"/api/v1/admin/users/{author}/repos",
        json={"name": "raced.workflow", "private": True, "auto_init": False},
    )
    assert made.status_code == 201, made.text
    other = {"workflow.yaml": DEFINITION["workflow.yaml"] + b"# the other maker's\n"}

    results = await asyncio.gather(
        git_host.workflows.create_workflow(acting["author"], author, "raced", DEFINITION),
        git_host.workflows.create_workflow(acting["author"], author, "raced", other),
        return_exceptions=True,
    )

    # The host refuses the later of two first commits at once, as a rejected
    # push, which Unicon reads as Conflict.
    refused = [result for result in results if isinstance(result, BaseException)]
    assert len(refused) == 1 and isinstance(refused[0], Conflict), results
    winner = DEFINITION if not isinstance(results[0], BaseException) else other
    workflow = next(result for result in results if not isinstance(result, BaseException))
    _, draft = await git_host.workflows.read_workflow_draft(
        acting["author"], workflow, "workflow.yaml"
    )
    assert draft.content == winner["workflow.yaml"]

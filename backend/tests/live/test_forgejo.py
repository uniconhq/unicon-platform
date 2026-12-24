"""The Forgejo implementation against a real Forgejo. These run only when
`UNICON_LIVE_FORGEJO_URL` and `UNICON_LIVE_FORGEJO_ADMIN_TOKEN` name a running
instance whose platform account may create users and orgs.
"""

import contextlib
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from tests.live.conftest import (
    LIVE,
    as_person,
    delete_org,
    delete_user,
    make_user,
)
from unicon.adapters.git_host.forgejo import ForgejoGitHost
from unicon.domain.content import ConflictToken
from unicon.domain.errors import Conflict, Forbidden, NotFound
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.ids import OrgId, ThreadId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.submissions import Note, Submitted
from unicon.domain.threads import ThreadKind
from unicon.domain.uploads import ATTRIBUTES_FILE, POINTER_MAX, attributes_text, pointer_text
from unicon.port.uploads import SubmissionPlace

NOW = datetime.now(UTC)

pytestmark = LIVE


@pytest.fixture(scope="module")
def user(admin: httpx.Client, stamp: str) -> Iterator[dict[str, Any]]:
    person = make_user(admin, f"live-{stamp}")
    yield person
    delete_user(admin, person["login"])


@pytest.fixture(scope="module")
def person(admin: httpx.Client, user: dict[str, Any]) -> AsUser:
    return as_person(admin, user)


@pytest.fixture(scope="module")
def org(admin: httpx.Client, stamp: str) -> Iterator[str]:
    name = f"live-org-{stamp}"
    yield name
    delete_org(admin, name)


@pytest.fixture(scope="module")
def account_name(admin: httpx.Client, org: str) -> Iterator[str]:
    """A username the tests make an account under; this removes it
    afterwards.
    """
    name = f"{org}-made"
    yield name
    admin.delete(f"/api/v1/admin/users/{name}", params={"purge": "true"})


async def _org_exists(git_host: ForgejoGitHost, org: str) -> None:
    with contextlib.suppress(Conflict):
        await git_host.orgs.create_org(OrgId(org), description="Live test org")
    await git_host.orgs.create_roles(OrgId(org))


async def test_a_user_is_found_deactivated_and_reactivated(
    git_host: ForgejoGitHost, user: dict[str, Any], admin: httpx.Client
) -> None:
    found = await git_host.identity.find_user(int(user["id"]))
    assert found.username == user["login"]

    await git_host.identity.deactivate_user(found.id)
    assert (await git_host.identity.find_user(found.id)).active is False
    admin.patch(
        f"/api/v1/admin/users/{found.username}",
        json={"active": True, "login_name": found.username, "source_id": 0},
    )
    assert (await git_host.identity.find_user(found.id)).active is True

    for off in (True, False):  # the tests after this one sign in as this user
        admin.patch(
            f"/api/v1/admin/users/{found.username}",
            json={"prohibit_login": off, "login_name": found.username, "source_id": 0},
        )
        assert (await git_host.identity.find_user(found.id)).active is not off


async def test_an_org_with_its_roles_and_a_contest_with_its_files(
    git_host: ForgejoGitHost, org: str, user: dict[str, Any], person: AsUser
) -> None:
    await git_host.orgs.create_org(OrgId(org), description="Live test org")
    with pytest.raises(Conflict):
        await git_host.orgs.create_org(OrgId(org), description="again")
    await git_host.orgs.create_roles(OrgId(org))
    await git_host.orgs.create_roles(OrgId(org))
    await git_host.orgs.create_thread_labels(OrgId(org))
    await git_host.orgs.create_thread_labels(OrgId(org))

    user_id = int(user["id"])
    await git_host.orgs.grant_role(user_id, Scope(org), Role.ADMIN)
    assert await git_host.orgs.roles_of(person) == (RoleGrant(Scope(org), Role.ADMIN),)
    assert [holder.id for holder in await git_host.orgs.holders_of(Scope(org), Role.ADMIN)] == [
        user_id
    ]

    contest = await git_host.content.create_contest(
        OrgId(org), "spring", {"contest.yaml": b"name: Spring\n"}
    )
    task = await git_host.content.create_task(contest, "sum", {"task.yaml": b"name: Sum\n"})
    await git_host.content.secure(contest)
    await git_host.content.secure(task)

    first = await git_host.content.read_file(PLATFORM, contest, "contest.yaml")
    assert first.content == b"name: Spring\n"
    await git_host.content.write_file(
        PLATFORM,
        contest,
        "contest.yaml",
        b"name: Spring 2026\n",
        message="Rename",
        expected=first.token,
    )
    with pytest.raises(Conflict):
        await git_host.content.write_file(
            PLATFORM, contest, "contest.yaml", b"stale\n", message="Stale", expected=first.token
        )
    with pytest.raises(Conflict):
        await git_host.content.write_file(
            PLATFORM, contest, "contest.yaml", b"new\n", message="New", expected=None
        )
    second = await git_host.content.read_file(PLATFORM, contest, "contest.yaml")
    assert second.content == b"name: Spring 2026\n"
    history = await git_host.content.history(PLATFORM, contest)
    assert [change.message for change in history] == ["Rename", "Create"]
    older = await git_host.content.read_file(
        PLATFORM, contest, "contest.yaml", at=history[1].version
    )
    assert older.content == b"name: Spring\n"
    (listed,) = await git_host.content.list_tree(PLATFORM, task)
    assert listed.path == "task.yaml" and listed.token is not None
    # The listing's token names the blob, which one batched read gives back.
    blobs = await git_host.content.read_blobs(PLATFORM, task, [ConflictToken(listed.token)])
    assert blobs == {
        listed.token: (await git_host.content.read_file(PLATFORM, task, "task.yaml")).content
    }
    # The person is an admin of the org, and still the platform alone writes
    # the task's files; one it writes for them names them its author.
    held = await git_host.content.read_file(person, task, "task.yaml")
    with pytest.raises(Forbidden):
        await git_host.content.write_file(
            person, task, "task.yaml", b"name: Pushed\n", message="Push", expected=held.token
        )
    await git_host.content.write_file(
        PLATFORM,
        task,
        "task.yaml",
        b"name: Saved\n",
        message="Save",
        expected=held.token,
        author=user_id,
    )
    (saved, _) = await git_host.content.history(PLATFORM, task)
    assert (saved.message, saved.author_id) == ("Save", user_id)

    await git_host.orgs.grant_role(user_id, Scope(org, "spring"), Role.MANAGER)
    assert RoleGrant(Scope(org, "spring"), Role.MANAGER) in await git_host.orgs.roles_of(person)
    await git_host.orgs.revoke_role(user_id, Scope(org, "spring"), Role.MANAGER)
    assert RoleGrant(Scope(org, "spring"), Role.MANAGER) not in await git_host.orgs.roles_of(person)


async def test_anyones_roles_are_read_as_the_platform_and_a_contest_role_comes_and_goes(
    git_host: ForgejoGitHost, org: str, user: dict[str, Any], person: AsUser, admin: httpx.Client
) -> None:
    await _org_exists(git_host, org)
    user_id = int(user["id"])
    contest = Scope(org, "roles")
    team = f"{org}.roles-observer"

    await git_host.orgs.grant_role(user_id, contest, Role.OBSERVER)
    try:
        read = await git_host.orgs.roles_of_user(user_id)
        assert RoleGrant(contest, Role.OBSERVER) in read
        assert set(read) == set(await git_host.orgs.roles_of(person))
        assert user_id in [
            holder.id for holder in await git_host.orgs.holders_of(contest, Role.OBSERVER)
        ]
        teams = admin.get(f"/api/v1/orgs/{org}/teams", params={"limit": 50}).json()
        (made,) = [entry for entry in teams if entry["name"] == team]
        assert made["includes_all_repositories"] is False
        members = admin.get(f"/api/v1/teams/{made['id']}/members").json()
        assert [member["login"] for member in members] == [user["login"]]

        await git_host.orgs.revoke_role(user_id, contest, Role.OBSERVER)
        assert RoleGrant(contest, Role.OBSERVER) not in await git_host.orgs.roles_of_user(user_id)
        assert admin.get(f"/api/v1/teams/{made['id']}/members").json() == []
    finally:
        for entry in admin.get(f"/api/v1/orgs/{org}/teams", params={"limit": 50}).json():
            if entry["name"].startswith(f"{org}.roles-"):
                admin.delete(f"/api/v1/teams/{entry['id']}")
    with pytest.raises(NotFound):
        await git_host.orgs.roles_of_user(2_000_000_000)


async def test_a_workspace_takes_submissions_as_the_contestant_at_their_own_commit(
    git_host: ForgejoGitHost, org: str, admin: httpx.Client, stamp: str
) -> None:
    account = make_user(admin, f"contestant-{stamp}")
    person = as_person(admin, account)
    member = [int(account["id"])]
    try:
        contest = await git_host.content.create_contest(
            OrgId(org), "autumn", {"contest.yaml": b"x\n"}
        )
        task = await git_host.content.create_task(contest, "sum", {"task.yaml": b"y\n"})
        contestant = ContestantOwner(uuid.UUID(int=int(account["id"])))
        workspace = await git_host.workspaces.open_workspace(contest, contestant, member)
        assert await git_host.workspaces.open_workspace(contest, contestant, member) == workspace
        for _ in range(2):
            await git_host.workspaces.open_submission_place(workspace, task, member)

        first = await git_host.workspaces.record_submission(
            person,
            workspace,
            task,
            {"main.py": b"print(1)\n"},
            Note("live-key-one", NOW, member[0]),
        )
        second = await git_host.workspaces.record_submission(
            person,
            workspace,
            task,
            {"files/submission/sum.py": b"print(2)\n", "submission.json": b"{}\n"},
            Note("live-key-two", NOW, member[0]),
        )
        assert await git_host.workspaces.list_submissions(workspace, task) == (first, second)
        assert [(made.number, made.note.key) for made in (first, second)] == [
            (1, "live-key-one"),
            (2, "live-key-two"),
        ]
        assert await git_host.workspaces.read_submission_file(
            person, first.id, "main.py", max_size=64
        ) == (b"print(1)\n")
        assert (
            await git_host.workspaces.read_submission_file(
                person, second.id, "files/submission/sum.py", max_size=64
            )
            == b"print(2)\n"
        )
        with pytest.raises(NotFound):
            await git_host.workspaces.read_submission_file(
                person, second.id, "main.py", max_size=64
            )
        owner = ContestantOwner(uuid.UUID(int=int(account["id"]))).segment
        repo = f"/api/v1/repos/{org}/autumn.sum.{owner}.sub"

        def held(submission: Submitted) -> bytes:
            """The large file as the submission's commit holds it."""
            return admin.get(
                f"{repo}/raw/files/submission/big.bin", params={"ref": submission.version}
            ).content

        pointer = pointer_text("a" * 64, 7)
        third = await git_host.workspaces.record_submission(
            person,
            workspace,
            task,
            {"files/submission/big.bin": pointer},
            Note("live-key-three", NOW, member[0]),
        )
        assert held(third) == pointer
        # The same path again, while the list names it: dropped before the
        # files are written, the new pointer is kept as itself.
        again = pointer_text("b" * 64, 8)
        fourth = await git_host.workspaces.record_submission(
            person,
            workspace,
            task,
            {"files/submission/big.bin": again},
            Note("live-key-four", NOW, member[0]),
        )
        assert held(fourth) == again
        assert await git_host.workspaces.read_submission_file(
            person, fourth.id, ATTRIBUTES_FILE, max_size=POINTER_MAX
        ) == attributes_text(["files/submission/big.bin"])

        tags = {tag["name"]: tag["commit"]["sha"] for tag in admin.get(f"{repo}/tags").json()}
        commits = admin.get(f"{repo}/commits", params={"sha": "main"}).json()
        by_sha = {commit["sha"]: commit for commit in commits}
        assert by_sha[tags["submission/1"]]["commit"]["message"].startswith("Submit")
        assert by_sha[tags["submission/1"]]["author"]["login"] == account["login"]
        assert tags["submission/1"] != tags["submission/2"]
        assert by_sha[tags["submission/4"]]["commit"]["message"].startswith("List the large files")
        with pytest.raises(NotFound):
            await git_host.workspaces.read_submission_file(
                person, second.id, ATTRIBUTES_FILE, max_size=POINTER_MAX
            )

        await git_host.workspaces.close_workspace(workspace, member)
        assert await git_host.workspaces.list_publications(task) == ()
        with pytest.raises((Forbidden, NotFound)):
            await git_host.workspaces.record_submission(
                person, workspace, task, {"main.py": b"late"}, Note("live-key-late", NOW, member[0])
            )
        assert await git_host.workspaces.list_submissions(workspace, task) == (
            first,
            second,
            third,
            fourth,
        )
    finally:
        delete_user(admin, account["login"])


async def test_a_person_off_their_place_is_refused_its_files_and_told_no_such_place_on_a_commit(
    git_host: ForgejoGitHost, org: str, admin: httpx.Client, stamp: str
) -> None:
    """What the fake repeats (tests/adapters/test_fake_submissions.py)."""
    account = make_user(admin, f"off-{stamp}")
    person, member = as_person(admin, account), [int(account["id"])]
    try:
        contest = await git_host.content.create_contest(
            OrgId(org), "summer", {"contest.yaml": b"x\n"}
        )
        task = await git_host.content.create_task(contest, "sum", {"task.yaml": b"y\n"})
        workspace = git_host.workspaces.workspace_of(contest, ContestantOwner(uuid.uuid4()))
        place = SubmissionPlace(workspace, task)

        async def holds() -> bool:
            return await git_host.uploads.holds(place, as_=person, digest="a" * 64, size=1)

        async def submit(key: str) -> Submitted:
            return await git_host.workspaces.record_submission(
                person, workspace, task, {"main.py": b"1"}, Note(key, NOW, member[0])
            )

        with pytest.raises(NotFound):
            await holds()
        with pytest.raises(NotFound):
            await submit("live-key-none")

        await git_host.workspaces.open_submission_place(workspace, task, member)
        assert not await holds()
        await git_host.workspaces.close_workspace(workspace, member)
        with pytest.raises(Forbidden):
            await holds()
        with pytest.raises(NotFound):
            await submit("live-key-off")

        await git_host.workspaces.open_submission_place(workspace, task, member)
        assert not await holds()
        assert (await submit("live-key-back")).number == 1
    finally:
        delete_user(admin, account["login"])


async def test_the_same_contestant_id_has_a_workspace_in_each_contest_of_the_org(
    git_host: ForgejoGitHost, org: str, user: dict[str, Any], person: AsUser
) -> None:
    first = await git_host.content.create_contest(OrgId(org), "one", {"contest.yaml": b"x\n"})
    second = await git_host.content.create_contest(OrgId(org), "two", {"contest.yaml": b"x\n"})
    owner = ContestantOwner(uuid.UUID(int=int(user["id"])))

    in_first = await git_host.workspaces.open_workspace(first, owner, [int(user["id"])])
    in_second = await git_host.workspaces.open_workspace(second, owner, [int(user["id"])])
    await git_host.threads.post_thread(person, in_second, ThreadKind.QUESTION, title="Q", body="?")

    await git_host.workspaces.close_workspace(in_first, [int(user["id"])])
    assert len(await git_host.threads.list_threads(person, in_second, ThreadKind.QUESTION)) == 1


async def test_threads_are_posted_edited_answered_and_closed(
    git_host: ForgejoGitHost, org: str
) -> None:
    contest = await git_host.content.create_contest(OrgId(org), "winter", {"contest.yaml": b"x\n"})
    thread = await git_host.threads.post_thread(
        PLATFORM, contest, ThreadKind.ANNOUNCEMENT, title="Welcome", body="Hello"
    )
    await git_host.threads.edit_thread(PLATFORM, thread.id, title="Welcome all", body="Hello all")
    await git_host.threads.comment(PLATFORM, thread.id, "Noted")
    await git_host.threads.mark_answered(PLATFORM, thread.id)
    await git_host.threads.mark_answered(PLATFORM, thread.id)

    (listed,) = await git_host.threads.list_threads(PLATFORM, contest, ThreadKind.ANNOUNCEMENT)
    assert (listed.id, listed.place, listed.number) == (thread.id, contest, thread.number)
    assert listed.title == "Welcome all"
    assert (listed.answered, listed.closed) == (True, True)
    assert [comment.body for comment in listed.comments] == ["Noted"]
    assert await git_host.threads.list_threads(PLATFORM, contest, ThreadKind.QUESTION) == ()

    await git_host.threads.unmark_answered(PLATFORM, thread.id)
    await git_host.threads.unmark_answered(PLATFORM, thread.id)
    read = await git_host.threads.read_thread(PLATFORM, thread.id)
    assert (read.answered, read.closed) == (False, False)
    await git_host.threads.close_thread(PLATFORM, thread.id)
    assert (await git_host.threads.read_thread(PLATFORM, thread.id)).closed is True
    await git_host.threads.reopen_thread(PLATFORM, thread.id)
    await git_host.threads.reopen_thread(PLATFORM, thread.id)
    reopened = await git_host.threads.read_thread(PLATFORM, thread.id)
    assert (reopened.closed, reopened.title) == (False, "Welcome all")


async def test_the_org_search_finds_the_open_questions_and_a_follow_up_reopens_one(
    git_host: ForgejoGitHost, org: str, admin: httpx.Client, stamp: str
) -> None:
    asker = make_user(admin, f"asker-{stamp}")
    person = as_person(admin, asker)
    contest = await git_host.content.create_contest(OrgId(org), "asking", {"contest.yaml": b"x\n"})
    workspace = await git_host.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=int(asker["id"]))), [int(asker["id"])]
    )
    thread = await git_host.threads.post_thread(
        person, workspace, ThreadKind.QUESTION, title="Input size?", body="How big?"
    )

    # The org is the module's, and other tests leave questions in their own
    # contests, so only what the search finds in this contest is counted.
    async def searched(*, open_only: bool = True) -> list[ThreadId]:
        found = await git_host.threads.search_threads(
            PLATFORM, OrgId(org), ThreadKind.QUESTION, open_only=open_only
        )
        return [entry.id for entry in found if entry.place == workspace]

    assert await searched() == [thread.id]

    await git_host.threads.mark_answered(PLATFORM, thread.id)
    assert await searched() == []
    assert await searched(open_only=False) == [thread.id]

    # The asker reads their desk and comments there; the label is the
    # platform's to take off on a follow-up, as `questions` does.
    await git_host.threads.comment(person, thread.id, "One more thing")
    with pytest.raises(Forbidden):
        await git_host.threads.unmark_answered(person, thread.id)
    await git_host.threads.unmark_answered(PLATFORM, thread.id)
    again = await git_host.threads.read_thread(person, thread.id)
    assert (again.answered, again.closed) == (False, False)


async def test_workflows_are_created_versioned_searched_and_copied(
    git_host: ForgejoGitHost, org: str
) -> None:
    workflow = await git_host.workflows.create_workflow(
        PLATFORM, org, "classic", {"workflow.yaml": b"steps: []\n"}
    )
    await git_host.workflows.create_workflow_version(PLATFORM, workflow, "v1")
    read = await git_host.workflows.read_workflow_file(PLATFORM, workflow, "v1", "workflow.yaml")
    assert read.content == b"steps: []\n"

    found = await git_host.workflows.search_public_workflows("classic")
    assert workflow in [entry.id for entry in found]
    assert next(entry for entry in found if entry.id == workflow).versions == ("v1",)

    copied = await git_host.workflows.copy_workflow(PLATFORM, workflow, "v1", org, "mine")
    _, copy = await git_host.workflows.read_workflow_draft(PLATFORM, copied, "workflow.yaml")
    assert copy.content == b"steps: []\n"


async def test_a_deleted_user_is_gone_and_their_questions_still_read(
    git_host: ForgejoGitHost, org: str, admin: httpx.Client, stamp: str
) -> None:
    leaver = make_user(admin, f"leaver-{stamp}")
    person = as_person(admin, leaver)
    contest = await git_host.content.create_contest(OrgId(org), "leaving", {"contest.yaml": b"x\n"})
    workspace = await git_host.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=int(leaver["id"]))), [int(leaver["id"])]
    )
    thread = await git_host.threads.post_thread(
        person, workspace, ThreadKind.QUESTION, title="Before I go", body="?"
    )
    await git_host.threads.comment(PLATFORM, thread.id, "An answer")
    await git_host.threads.comment(person, thread.id, "Thanks")
    await git_host.workflows.create_workflow(
        person, leaver["login"], "private", {"workflow.yaml": b"steps: []\n"}
    )

    await git_host.identity.delete_user(int(leaver["id"]))

    with pytest.raises(NotFound):
        await git_host.identity.find_user(int(leaver["id"]))
    assert admin.get(f"/api/v1/repos/{leaver['login']}/private.workflow").status_code == 404
    (listed,) = await git_host.threads.list_threads(PLATFORM, workspace, ThreadKind.QUESTION)
    assert listed.title == "Before I go"
    assert listed.author_id is None
    assert [comment.body for comment in listed.comments] == ["An answer", "Thanks"]
    assert listed.comments[1].author_id is None


async def test_an_account_is_made_once_and_found_by_its_name(
    git_host: ForgejoGitHost, org: str, account_name: str
) -> None:
    await _org_exists(git_host, org)
    password = "live-" + secrets.token_urlsafe(12)

    account = await git_host.identity.create_user(
        account_name,
        f"{account_name}@unicon.invalid",
        password,
        must_change_password=False,
    )
    with pytest.raises(Conflict):
        await git_host.identity.create_user(
            account_name, f"{account_name}@unicon.invalid", password, must_change_password=False
        )
    assert await git_host.identity.find_user_by_username(account_name) == account
    assert account.username == account_name

    await git_host.orgs.grant_role(account.id, Scope(org), Role.OBSERVER)
    await git_host.orgs.revoke_role(account.id, Scope(org), Role.OBSERVER)
    assert RoleGrant(Scope(org), Role.OBSERVER) not in await git_host.orgs.roles_of_user(account.id)


async def test_a_role_team_made_a_repository_admin_is_given_write_back(
    git_host: ForgejoGitHost, admin: httpx.Client, stamp: str
) -> None:
    org = f"live-perm-{stamp}"
    await git_host.orgs.create_org(OrgId(org), description="Live permission check")
    try:
        await git_host.orgs.create_roles(OrgId(org))
        teams = {team["name"]: team for team in admin.get(f"/api/v1/orgs/{org}/teams").json()}
        widened = teams[f"{org}-admin"]
        assert widened["permission"] == "write"
        patched = admin.patch(
            f"/api/v1/teams/{widened['id']}",
            json={"name": widened["name"], "permission": "admin", "units": ["repo.code"]},
        )
        assert patched.status_code == 200, patched.text
        assert admin.get(f"/api/v1/teams/{widened['id']}").json()["permission"] == "admin"

        await git_host.orgs.create_roles(OrgId(org))

        after = {team["name"]: team for team in admin.get(f"/api/v1/orgs/{org}/teams").json()}
        assert after[f"{org}-admin"]["permission"] == "write"
        assert after[f"{org}-manager"]["permission"] == "write"
        assert after[f"{org}-observer"]["permission"] == "read"
        assert f"{org}-ci" not in after
    finally:
        delete_org(admin, org)


async def test_the_addresses_the_git_host_confirmed_are_read_for_a_person(
    git_host: ForgejoGitHost, admin: httpx.Client, stamp: str
) -> None:
    person = make_user(admin, f"emails-{stamp}")
    try:
        confirmed = await git_host.identity.verified_emails(int(person["id"]))
    finally:
        delete_user(admin, person["login"])

    assert confirmed == (person["email"],)


async def test_a_contestants_place_sheds_a_former_member_and_sharing_makes_the_members_exact(
    git_host: ForgejoGitHost, org: str, admin: httpx.Client, stamp: str
) -> None:
    first = make_user(admin, f"teamone-{stamp}")
    second = make_user(admin, f"teamtwo-{stamp}")
    both = [int(first["id"]), int(second["id"])]
    try:
        contest = await git_host.content.create_contest(
            OrgId(org), "teams", {"contest.yaml": b"x\n"}
        )
        task = await git_host.content.create_task(contest, "sum", {"task.yaml": b"y\n"})
        workspace = git_host.workspaces.workspace_of(contest, ContestantOwner(uuid.uuid4()))
        await git_host.workspaces.open_submission_place(workspace, task, both)
        place = next(
            entry["name"]
            for entry in admin.get(f"/api/v1/orgs/{org}/repos", params={"limit": 50}).json()
            if entry["name"].startswith("teams.sum.contestant")
        )

        def logins() -> set[str]:
            found = admin.get(f"/api/v1/repos/{org}/{place}/collaborators").json()
            return {str(person["login"]) for person in found}

        assert logins() == {first["login"], second["login"]}
        # The second left, and a change that failed halfway left them on it.
        await git_host.workspaces.open_submission_place(workspace, task, both[:1])
        assert logins() == {first["login"]}
        await git_host.workspaces.share_workspace(workspace, both)
        assert logins() == {first["login"], second["login"]}
        await git_host.workspaces.share_workspace(workspace, both[1:])
        assert logins() == {second["login"]}
    finally:
        delete_user(admin, first["login"])
        delete_user(admin, second["login"])

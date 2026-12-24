"""The in-memory git host behaves like a git host: a path from org to submission
completes against it, every call is recorded with its identity, and it refuses
what a real git host refuses.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest

from unicon.adapters.fakes import FakeAdapters
from unicon.domain.content import ConflictToken, EntryKind
from unicon.domain.errors import Conflict, Forbidden, NotFound, Rejected
from unicon.domain.identity import PLATFORM, AsUser, Platform
from unicon.domain.ids import (
    ContestId,
    OrgId,
    TaskId,
    ThreadId,
    VersionId,
    WorkflowId,
    WorkspaceId,
)
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.submissions import Note
from unicon.domain.threads import ThreadKind
from unicon.port.uploads import WorkflowPlace

NOW = datetime(2026, 9, 30, 9, 59, 58, tzinfo=UTC)

U8 = ContestantOwner(uuid.UUID(int=8)).segment
"""The workspace segments of the contestants these tests name by number."""


def _as(fake: FakeAdapters, user_id: int) -> AsUser:
    return AsUser(user_id=user_id, credential=fake.mint(user_id))


async def test_a_path_from_org_to_submission_completes(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"x"})
    task = await fake.content.create_task(contest, "sum", {"task.yaml": b"y"})
    head = await fake.content.list_files(PLATFORM, task)
    publication = await fake.workspaces.publish(task, head.version, "grading_changed: false\n")
    workspace = await fake.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=8)), [8]
    )
    await fake.workspaces.open_submission_place(workspace, task, [8])
    bob = _as(fake, 8)
    submission = await fake.workspaces.record_submission(
        bob, workspace, task, {"main.py": b"print(1)"}, Note("key-12345678", NOW, 8)
    )

    assert [entry.id for entry in await fake.workspaces.list_publications(task)] == [publication]
    assert await fake.workspaces.list_submissions(workspace, task) == (submission,)
    assert (submission.number, submission.note.key) == (1, "key-12345678")
    assert await fake.orgs.roles_of(_as(fake, 7)) == (RoleGrant(Scope("acme"), Role.ADMIN),)
    assert fake.calls_to("record_submission")[0].identity == bob
    fake.add_user(9, "eve")
    with pytest.raises(NotFound):
        await fake.workspaces.record_submission(
            _as(fake, 9), workspace, task, {"a": b"b"}, Note("key-87654321", NOW, 8)
        )


async def test_a_tasks_observer_can_read_its_submission_repository(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"x"})
    task = await fake.content.create_task(contest, "sum", {"task.yaml": b"y"})
    workspace = await fake.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=8)), [8]
    )
    await fake.workspaces.open_submission_place(workspace, task, [8])
    fake.add_user(9, "ada")
    fake.add_user(10, "bea")
    await fake.orgs.grant_role(9, Scope("acme", "spring", "sum"), Role.OBSERVER)
    await fake.orgs.grant_role(10, Scope("acme", "spring", "other"), Role.OBSERVER)

    submission = next(repo for name, repo in fake.state.repos.items() if name[1].endswith(".sub"))
    desk = next(repo for name, repo in fake.state.repos.items() if name[1].endswith(".desk"))

    assert Scope("acme", "spring", "sum") in submission.teams
    assert Scope("acme", "spring") in submission.teams
    assert fake.state.may_read(9, submission)
    assert not fake.state.may_read(10, submission)
    assert Scope("acme", "spring", "sum") not in desk.teams


@pytest.mark.parametrize(
    "call",
    [
        lambda fake: fake.content.create_task(ContestId("acme"), "sum", {}),
        lambda fake: fake.workspaces.list_publications(TaskId("acme/spring")),
        lambda fake: fake.workspaces.list_submissions(
            WorkspaceId("acme/spring/sum"), TaskId("acme/spring/sum")
        ),
        lambda fake: fake.workflows.star_workflow(PLATFORM, WorkflowId("ada")),
        lambda fake: fake.threads.close_thread(PLATFORM, ThreadId("acme/spring.contest")),
        lambda fake: fake.threads.reopen_thread(PLATFORM, ThreadId("acme/spring.contest")),
    ],
)
async def test_a_malformed_id_names_nothing(
    fake: FakeAdapters, call: Callable[[FakeAdapters], Awaitable[object]]
) -> None:
    with pytest.raises(NotFound):
        await call(fake)


async def test_every_call_is_recorded_with_its_identity(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.MANAGER)
    ada = _as(fake, 7)
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {})
    await fake.content.write_file(ada, contest, "contest.yaml", b"x", message="Edit", expected=None)

    assert fake.calls_to("write_file")[-1].identity == ada
    assert fake.calls_to("create_org")[0].identity is PLATFORM
    fake.reset_calls()
    assert fake.calls == []


async def test_a_stale_conflict_check_is_refused(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.MANAGER)
    ada = _as(fake, 7)
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"one"})
    first = await fake.content.read_file(ada, contest, "contest.yaml")
    await fake.content.write_file(
        ada, contest, "contest.yaml", b"two", message="Edit", expected=first.token
    )

    with pytest.raises(Conflict):
        await fake.content.write_file(
            ada, contest, "contest.yaml", b"three", message="Edit", expected=first.token
        )
    with pytest.raises(Conflict):
        await fake.content.write_file(
            ada, contest, "contest.yaml", b"four", message="Create", expected=None
        )


async def test_a_protected_version_by_anyone_but_the_platform_is_refused(
    fake: FakeAdapters,
) -> None:
    ada = _as(fake, 7)
    workflow = await fake.workflows.create_workflow(ada, "ada", "classic", {"workflow.yaml": b""})
    await fake.workflows.create_workflow_version(ada, workflow, "v1")

    with pytest.raises(Forbidden):
        await fake.workflows.create_workflow_version(ada, workflow, "published/1")
    assert isinstance(fake.calls_to("create_workflow_version")[-1].identity, AsUser)


async def test_only_the_platform_creates_a_repository(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)

    for owner in ("ada", "acme"):
        with pytest.raises(Forbidden):
            fake.state.create_repo(_as(fake, 7), owner, "made.workflow", {})
    assert fake.state.repos == {}
    made = fake.state.create_repo(PLATFORM, "ada", "made.workflow", {})
    assert (made.owner, made.name) == ("ada", "made.workflow")


async def test_a_persons_workflow_is_public_and_written_as_the_platform_in_their_name(
    fake: FakeAdapters,
) -> None:
    ada, bob = _as(fake, 7), _as(fake, 8)

    workflow = await fake.workflows.create_workflow(
        ada, "ada", "own", {"workflow.yaml": b"steps: []"}
    )
    assert await fake.content.secure(WorkflowPlace(workflow)) == 2
    assert await fake.content.secure(WorkflowPlace(workflow)) == 0
    await fake.workflows.create_workflow_version(ada, workflow, "v1")
    await fake.workflows.write_workflow_file(
        ada, workflow, "README.md", b"hi", expected=None, message="Edit"
    )

    read = await fake.workflows.read_workflow_file(bob, workflow, "v1", "workflow.yaml")
    assert read.content == b"steps: []"
    (owned,) = await fake.workflows.workflows_owned_by(7)
    assert (owned.id, owned.owner) == (workflow, "ada")
    repo = fake.state.repo("ada", "own.workflow")
    assert [change.author_id for change in repo.history] == [7, 7]
    assert (repo.platform_only, repo.rewrites_refused, repo.reserved, repo.actions) == (
        True,
        True,
        {""},
        False,
    )
    assert repo.every_branch_platform_only is True
    await fake.workflows.require_workflow_write(ada, workflow)
    with pytest.raises(Forbidden):
        await fake.workflows.require_workflow_write(bob, workflow)
    with pytest.raises(Forbidden):
        await fake.workflows.create_workflow_version(bob, workflow, "v2")


async def test_a_workflows_files_are_listed_and_read_at_one_commit(fake: FakeAdapters) -> None:
    ada, bob = _as(fake, 7), _as(fake, 8)
    workflow = await fake.workflows.create_workflow(
        ada,
        "ada",
        "own",
        {"workflow.yaml": b"steps: []", "diff/diff.py": b"old"},
    )
    repo = fake.state.repo("ada", "own.workflow")
    first = VersionId(repo.head)
    fake.state.commit(repo, {"diff/diff.py": b"new", "diff/program.yaml": b"{}"}, "edit", 7)

    listed = await fake.workflows.workflow_files(ada, workflow, first)
    read = await fake.workflows.read_workflow_at(ada, workflow, first, "diff/diff.py")

    assert (listed.version, set(listed.tokens)) == (first, {"workflow.yaml", "diff/diff.py"})
    assert listed.has("diff/") and not listed.has("diff/program.yaml")
    assert read.content == b"old"
    with pytest.raises(NotFound):
        await fake.workflows.read_workflow_at(ada, workflow, first, "diff/program.yaml")
    assert (await fake.workflows.read_workflow_at(bob, workflow, first, "workflow.yaml")).content


async def test_a_workflow_version_is_the_commit_it_names(fake: FakeAdapters) -> None:
    ada, bob = _as(fake, 7), _as(fake, 8)
    workflow = await fake.workflows.create_workflow(
        ada, "ada", "own", {"workflow.yaml": b"steps: []"}
    )
    await fake.workflows.create_workflow_version(ada, workflow, "v1")
    first = fake.state.repo("ada", "own.workflow").head
    fake.state.commit(fake.state.repo("ada", "own.workflow"), {"a": b"b"}, "edit", 7)

    assert await fake.workflows.workflow_version(bob, workflow, "v1") == first
    with pytest.raises(NotFound):
        await fake.workflows.workflow_version(ada, workflow, "v2")


async def test_an_org_workflow_is_written_by_its_managers_and_read_by_anyone(
    fake: FakeAdapters,
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    fake.add_user(9, "eve")
    await fake.orgs.grant_role(7, Scope("acme"), Role.MANAGER)
    await fake.orgs.grant_role(8, Scope("acme"), Role.OBSERVER)
    manager, observer, eve = (_as(fake, user) for user in (7, 8, 9))

    workflow = await fake.workflows.create_workflow(
        manager, "acme", "grading", {"workflow.yaml": b"steps: []"}
    )
    await fake.workflows.create_workflow_version(manager, workflow, "v1")

    for reader in (observer, eve):
        read = await fake.workflows.read_workflow_file(reader, workflow, "v1", "workflow.yaml")
        assert read.content == b"steps: []"
    for writer in (observer, eve):
        with pytest.raises(Forbidden):
            await fake.workflows.create_workflow_version(writer, workflow, "v2")


async def test_a_repository_a_person_may_not_read_is_told_as_not_there(
    fake: FakeAdapters,
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"x"})

    with pytest.raises(NotFound):
        await fake.content.read_file(_as(fake, 8), contest, "contest.yaml")
    assert (await fake.content.read_file(_as(fake, 7), contest, "contest.yaml")).content == b"x"
    assert (await fake.content.read_file(PLATFORM, contest, "contest.yaml")).content == b"x"


async def test_a_contest_manager_reads_a_question_and_a_stranger_does_not(
    fake: FakeAdapters,
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    fake.add_user(9, "eve")
    await fake.orgs.grant_role(9, Scope("acme", "spring"), Role.MANAGER)
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {})
    workspace = await fake.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=8)), [8]
    )
    bob = _as(fake, 8)
    await fake.threads.post_thread(bob, workspace, ThreadKind.QUESTION, title="Q", body="?")
    autumn = await fake.content.create_contest(OrgId("acme"), "autumn", {})
    other = await fake.workspaces.open_workspace(autumn, ContestantOwner(uuid.UUID(int=8)), [8])
    assert await fake.threads.list_threads(bob, other, ThreadKind.QUESTION) == ()

    assert len(await fake.threads.list_threads(bob, workspace, ThreadKind.QUESTION)) == 1
    assert len(await fake.threads.list_threads(_as(fake, 9), workspace, ThreadKind.QUESTION)) == 1
    with pytest.raises(NotFound):
        await fake.threads.list_threads(_as(fake, 7), workspace, ThreadKind.QUESTION)


async def test_a_copy_carries_the_mark_and_belongs_to_the_copier(fake: FakeAdapters) -> None:
    ada, bob = _as(fake, 7), _as(fake, 8)
    source = await fake.workflows.create_workflow(ada, "ada", "classic", {"workflow.yaml": b"v"})
    await fake.workflows.create_workflow_version(ada, source, "v1")

    copied = await fake.workflows.copy_workflow(bob, source, "v1", "bob", "mine")

    owned = await fake.workflows.workflows_owned_by(8)
    assert [workflow.id for workflow in owned] == [copied]
    assert (await fake.workflows.search_public_workflows("classic"))[0].id == source


async def test_deleting_a_user_removes_them_and_what_they_own(fake: FakeAdapters) -> None:
    ada = _as(fake, 7)
    await fake.workflows.create_workflow(ada, "ada", "classic", {})
    await fake.identity.delete_user(7)

    with pytest.raises(NotFound):
        await fake.identity.find_user(7)
    assert fake.state.repos == {}
    assert isinstance(fake.calls_to("delete_user")[0].identity, Platform)


async def test_a_deleted_users_questions_still_read_as_nobodys(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {})
    workspace = await fake.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=8)), [8]
    )
    bob = _as(fake, 8)
    thread = await fake.threads.post_thread(
        bob, workspace, ThreadKind.QUESTION, title="Q", body="?"
    )
    await fake.threads.comment(PLATFORM, thread.id, "A")
    await fake.threads.comment(bob, thread.id, "Thanks")

    await fake.identity.delete_user(8)

    (listed,) = await fake.threads.list_threads(PLATFORM, workspace, ThreadKind.QUESTION)
    assert listed.author_id is None
    assert [comment.author_id for comment in listed.comments] == [None, None]
    assert [comment.body for comment in listed.comments] == ["A", "Thanks"]


async def test_an_account_is_made_and_found_by_its_name_in_any_case(
    fake: FakeAdapters,
) -> None:
    account = await fake.identity.create_user(
        "carol", "carol@unicon.invalid", "pw-1", must_change_password=False
    )
    assert account.id == 9
    assert await fake.identity.find_user_by_username("Carol") == account
    with pytest.raises(Conflict):
        await fake.identity.create_user("carol", "x@y", "pw", must_change_password=False)
    with pytest.raises(NotFound):
        await fake.identity.find_user_by_username("nobody")
    assert "pw-1" not in str(fake.calls_to("create_user")[0].arguments)


async def test_anyones_roles_are_read_as_the_platform(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(8, Scope("acme"), Role.OBSERVER)
    await fake.orgs.grant_role(8, Scope("acme", "spring", "sum"), Role.MANAGER)

    assert set(await fake.orgs.roles_of_user(8)) == {
        RoleGrant(Scope("acme"), Role.OBSERVER),
        RoleGrant(Scope("acme", "spring", "sum"), Role.MANAGER),
    }
    assert await fake.orgs.roles_of_user(7) == ()
    assert fake.calls_to("roles_of_user")[0].identity == PLATFORM
    with pytest.raises(NotFound):
        await fake.orgs.roles_of_user(99)


async def test_every_holder_is_listed_and_every_one_can_be_revoked(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    other = fake.add_user(9, "carol")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    await fake.orgs.grant_role(other.id, Scope("acme"), Role.ADMIN)

    holders = await fake.orgs.holders_of(Scope("acme"), Role.ADMIN)
    assert [holder.id for holder in holders] == [7, 9]
    await fake.orgs.revoke_role(other.id, Scope("acme"), Role.ADMIN)
    await fake.orgs.revoke_role(7, Scope("acme"), Role.ADMIN)
    assert await fake.orgs.holders_of(Scope("acme"), Role.ADMIN) == ()


async def test_an_orgs_description_and_display_name_are_updated(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")

    await fake.orgs.update_org(OrgId("acme"), description="Acme Corp", display_name="ACME")
    assert (fake.state.orgs["acme"].description, fake.state.orgs["acme"].display_name) == (
        "Acme Corp",
        "ACME",
    )


async def _contest_and_task(fake: FakeAdapters) -> tuple[ContestId, TaskId]:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"c"})
    task = await fake.content.create_task(contest, "sum", {"task.yaml": b"t", "data/a.in": b"1"})
    return contest, task


async def test_a_contest_role_reaches_a_task_only_once_it_is_secured(fake: FakeAdapters) -> None:
    contest, task = await _contest_and_task(fake)
    await fake.orgs.grant_role(8, Scope("acme", "spring"), Role.MANAGER)
    bob = _as(fake, 8)

    with pytest.raises(NotFound):
        await fake.content.read_file(bob, task, "task.yaml")
    assert await fake.content.secure(contest) == 5
    assert await fake.content.secure(task) == 9
    assert await fake.content.secure(task) == 0

    assert (await fake.content.read_file(bob, task, "task.yaml")).content == b"t"
    repo = fake.state.repos[("acme", "spring.sum.task")]
    assert repo.teams == {Scope("acme", "spring"), Scope("acme", "spring", "sum")}
    assert (repo.rewrites_refused, repo.platform_only) == (True, True)
    assert (repo.every_branch_platform_only, repo.actions) == (True, True)
    assert repo.reserved == {""}
    contest_repo = fake.state.repos[("acme", "spring.contest")]
    assert (contest_repo.every_branch_platform_only, contest_repo.actions) == (False, False)
    assert fake.state.repos[("acme", "spring.contest")].reserved == set()
    repo.teams.discard(Scope("acme", "spring"))
    assert await fake.content.secure(task) == 3
    assert {call.identity for call in fake.calls_to("secure")} == {PLATFORM}


async def test_contests_and_tasks_are_there_and_listed_as_the_reader_sees_them(
    fake: FakeAdapters,
) -> None:
    contest, task = await _contest_and_task(fake)
    other = await fake.content.create_contest(OrgId("acme"), "autumn", {})
    await fake.content.secure(contest)
    await fake.content.secure(other)
    await fake.orgs.grant_role(8, Scope("acme", "autumn"), Role.OBSERVER)

    assert await fake.content.exists(task) is True
    assert await fake.content.exists(TaskId("acme/spring/nope")) is False
    assert await fake.content.list_contests(PLATFORM, OrgId("acme")) == (other, contest)
    assert await fake.content.list_contests(_as(fake, 8), OrgId("acme")) == (other,)
    assert await fake.content.list_tasks(PLATFORM, contest) == (task,)
    assert await fake.content.list_tasks(_as(fake, 8), contest) == ()


async def test_a_folder_is_listed_at_the_head_and_a_file_is_no_folder(fake: FakeAdapters) -> None:
    _, task = await _contest_and_task(fake)
    await fake.content.save_files(
        PLATFORM, task, {"notes/a.in": b"1"}, expected={}, message="Add a file"
    )
    head = await fake.content.save_files(
        PLATFORM, task, {"notes/more/b.in": b"2"}, expected={}, message="Add another"
    )

    listed = await fake.content.list_tree(PLATFORM, task, "notes")

    assert [(each.path, each.kind, each.version) for each in listed] == [
        ("notes/a.in", EntryKind.FILE, head),
        ("notes/more", EntryKind.DIRECTORY, None),
    ]
    for path in ("nope", "notes/a.in"):
        with pytest.raises(NotFound):
            await fake.content.list_tree(PLATFORM, task, path)


@pytest.mark.parametrize("many", [False, True])
async def test_a_revoked_authors_write_changes_nothing(fake: FakeAdapters, many: bool) -> None:
    _, task = await _contest_and_task(fake)
    await fake.content.secure(task)
    scope = Scope("acme", "spring", "sum")
    await fake.orgs.grant_role(7, scope, Role.MANAGER)
    assert await fake.content.may_write(task, 7)
    await fake.orgs.revoke_role(7, scope, Role.MANAGER)
    assert not await fake.content.may_write(task, 7)
    before = await fake.content.list_files(PLATFORM, task)
    with pytest.raises(Forbidden, match="no longer have write access"):
        if many:
            await fake.content.save_files(
                PLATFORM,
                task,
                {"new.txt": b"a"},
                expected={},
                message="Save",
                author=7,
            )
        else:
            await fake.content.write_file(
                PLATFORM,
                task,
                "new.txt",
                b"a",
                expected=None,
                message="Save",
                author=7,
            )
    assert await fake.content.list_files(PLATFORM, task) == before
    fake.reset_calls()
    await fake.content.write_file(
        PLATFORM,
        task,
        "new.txt",
        b"a",
        expected=None,
        message="Save",
    )
    assert not fake.calls_to("may_write")


async def test_a_save_is_one_change_as_the_person_checked_file_by_file(fake: FakeAdapters) -> None:
    _, task = await _contest_and_task(fake)
    await fake.orgs.grant_role(7, Scope("acme"), Role.MANAGER)
    ada = _as(fake, 7)
    before = await fake.content.list_files(ada, task)
    history = len(fake.state.repos[("acme", "spring.sum.task")].history)

    with pytest.raises(Conflict):
        await fake.content.save_files(
            ada,
            task,
            {"task.yaml": b"t2", "data/b.in": b"2"},
            expected={"task.yaml": ConflictToken("stale")},
            message="Save",
        )
    with pytest.raises(Conflict):
        await fake.content.save_files(ada, task, {"data/a.in": b"9"}, expected={}, message="Save")
    assert len(fake.state.repos[("acme", "spring.sum.task")].history) == history

    version = await fake.content.save_files(
        ada,
        task,
        {"task.yaml": b"t2", "data/b.in": b"2", "data/a.in": None},
        expected={"task.yaml": before.tokens["task.yaml"], "data/a.in": before.tokens["data/a.in"]},
        message="Save",
    )

    after = await fake.content.list_files(ada, task)
    assert after.version == version
    assert sorted(after.tokens) == ["data/b.in", "task.yaml"]
    assert after.has("data/") and not after.has("checker/")
    (change, *_) = await fake.content.history(ada, task)
    assert (change.version, change.author_id, change.message) == (version, 7, "Save")
    assert [entry.version for entry in await fake.content.history(ada, task, "data/b.in")] == [
        version
    ]
    old = await fake.content.read_file(ada, task, "task.yaml", at=before.version)
    assert old.content == b"t"
    assert (await fake.content.list_files(ada, task, at=before.version)).tokens == before.tokens


async def test_a_publication_names_a_version_with_its_note_and_numbers_follow(
    fake: FakeAdapters,
) -> None:
    _, task = await _contest_and_task(fake)
    first = await fake.content.list_files(PLATFORM, task)
    await fake.content.save_files(
        PLATFORM, task, {"statement.md": b"s"}, expected={}, message="Save"
    )
    second = await fake.content.list_files(PLATFORM, task)

    one = await fake.workspaces.publish(task, first.version, "grading_changed: false\n")
    two = await fake.workspaces.publish(
        task, second.version, "grading_changed: true\nchanges:\n- limits.rate changed\n"
    )

    listed = await fake.workspaces.list_publications(task)
    assert [(entry.id, entry.number, entry.version) for entry in listed] == [
        (one, 1, first.version),
        (two, 2, second.version),
    ]
    assert (listed[0].grading_changed, listed[0].changes) == (False, ())
    assert (listed[1].grading_changed, listed[1].changes) == (True, ("limits.rate changed",))
    assert second.version == fake.state.repos[("acme", "spring.sum.task")].head
    with pytest.raises(NotFound):
        await fake.workspaces.publish(task, VersionId("nowhere"), "")


async def test_a_former_member_on_a_workspace_repo_is_taken_off(fake: FakeAdapters) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"x"})
    await fake.workspaces.open_workspace(contest, ContestantOwner(uuid.UUID(int=8)), [8])
    # Not finished for 8 any more, as a try that stopped halfway leaves it,
    # and 7, who left the contestant, still on it.
    desk = fake.state.repos[("acme", f"spring.{U8}.desk")]
    desk.readers.discard(8)
    desk.writers.add(7)

    await fake.workspaces.open_workspace(contest, ContestantOwner(uuid.UUID(int=8)), [8])

    assert (desk.readers, desk.writers) == ({8}, set())


async def test_the_fake_refuses_to_delete_an_org_with_a_place() -> None:
    fake = FakeAdapters()
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"name: S\n"})

    with pytest.raises(Rejected):
        await fake.orgs.delete_org(OrgId("acme"))

    await fake.content.delete_place(ContestId("acme/spring"))
    await fake.orgs.delete_org(OrgId("acme"))
    await fake.orgs.delete_org(OrgId("acme"))
    await fake.content.delete_place(ContestId("acme/spring"))

    assert fake.state.orgs == {}
    assert fake.state.repos == {}


async def test_an_account_whose_email_is_taken_is_a_conflict(fake: FakeAdapters) -> None:
    await fake.identity.create_user("zed", "z@unicon.invalid", "pw", must_change_password=True)

    with pytest.raises(Conflict):
        await fake.identity.create_user("bob", "A@unicon.invalid", "pw", must_change_password=True)

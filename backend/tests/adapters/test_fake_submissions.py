"""The in-memory git host's submissions, upload door and run logs behave as a
real git host's do.
"""

import hashlib
import io
import uuid
from datetime import UTC, datetime

import pytest

from unicon.adapters.fakes import FakeAdapters
from unicon.domain.errors import Forbidden, NotFound, Rejected, Unavailable
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.ids import OrgId, SubmissionId, TaskId, WorkspaceId
from unicon.domain.names import ContestantOwner
from unicon.domain.submissions import Note
from unicon.port.uploads import SubmissionPlace, TaskPlace

NOW = datetime(2026, 9, 30, 9, 59, 58, tzinfo=UTC)

U8 = ContestantOwner(uuid.UUID(int=8)).segment
"""The workspace segments of the contestants these tests name by number."""


async def _place(fake: FakeAdapters) -> tuple[WorkspaceId, TaskId, AsUser]:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    contest = await fake.content.create_contest(OrgId("acme"), "spring", {"contest.yaml": b"c"})
    task = await fake.content.create_task(contest, "sum", {"task.yaml": b"t"})
    workspace = await fake.workspaces.open_workspace(
        contest, ContestantOwner(uuid.UUID(int=8)), [8]
    )
    await fake.workspaces.open_submission_place(workspace, task, [8])
    return workspace, task, AsUser(8, fake.mint(8))


async def test_a_submission_holds_exactly_its_files_and_carries_its_key(fake: FakeAdapters) -> None:
    workspace, task, bob = await _place(fake)

    first = await fake.workspaces.record_submission(
        bob,
        workspace,
        task,
        {"files/a/x.py": b"1", "submission.json": b"{}"},
        Note("first-key", NOW, 8),
    )
    second = await fake.workspaces.record_submission(
        bob,
        workspace,
        task,
        {"files/a/y.py": b"2", "submission.json": b"{}"},
        Note("second-key", NOW, 8),
    )

    assert [
        (made.number, made.note.key)
        for made in await fake.workspaces.list_submissions(workspace, task)
    ] == [(1, "first-key"), (2, "second-key")]
    repo = fake.state.repos[("acme", f"spring.sum.{U8}.sub")]
    assert sorted(repo.snapshots[second.version]) == ["files/a/y.py", "submission.json"]
    assert repo.versions["submission/1"] == first.version
    assert repo.history[-1].author_id == 8
    assert (
        await fake.workspaces.read_submission_file(bob, first.id, "files/a/x.py", max_size=1)
        == b"1"
    )
    with pytest.raises(NotFound):
        await fake.workspaces.read_submission_file(bob, second.id, "files/a/x.py", max_size=1)


async def test_a_number_another_took_first_is_taken_by_the_next(fake: FakeAdapters) -> None:
    workspace, task, bob = await _place(fake)
    fake.racing_submissions = 1

    made = await fake.workspaces.record_submission(
        bob, workspace, task, {"submission.json": b"{}"}, Note("racing-key", NOW, 8)
    )

    assert made.number == 2
    listed = await fake.workspaces.list_submissions(workspace, task)
    assert [(entry.number, entry.note.key) for entry in listed] == [
        (1, "racing-key-1"),
        (2, "racing-key"),
    ]


async def test_a_lost_answer_leaves_the_submission_named(fake: FakeAdapters) -> None:
    workspace, task, bob = await _place(fake)
    fake.lose_submission_answer = True

    with pytest.raises(Unavailable):
        await fake.workspaces.record_submission(
            bob, workspace, task, {"submission.json": b"{}"}, Note("lost-key-1", NOW, 8)
        )

    [made] = await fake.workspaces.list_submissions(workspace, task)
    assert made.note.key == "lost-key-1"


async def test_the_door_takes_only_the_bytes_its_address_names(fake: FakeAdapters) -> None:
    workspace, task, bob = await _place(fake)
    place = SubmissionPlace(workspace, task)
    content = b"the model's weights"
    digest, size = hashlib.sha256(content).hexdigest(), len(content)

    assert not await fake.uploads.holds(place, as_=bob, digest=digest, size=size)
    door = fake.uploads.door(place, as_=bob, digest=digest, size=size)

    # The git host hashes what arrives and keeps nothing that is not what the
    # address names, so a claim on its own buys nothing.
    with pytest.raises(Rejected):
        fake.uploads.send(door.path, door.authorization, b"x" * size)
    with pytest.raises(Rejected):
        fake.uploads.send(door.path, door.authorization, content + b"!")
    assert not await fake.uploads.holds(place, as_=bob, digest=digest, size=size)

    fake.uploads.send(door.path, door.authorization, content)
    assert await fake.uploads.holds(place, as_=bob, digest=digest, size=size)
    # Sending it again after a dropped line is the same upload, not a second.
    fake.uploads.send(door.path, door.authorization, content)


async def test_an_address_is_no_use_without_the_credential_it_came_with(
    fake: FakeAdapters,
) -> None:
    workspace, task, bob = await _place(fake)
    place = SubmissionPlace(workspace, task)
    content = b"private"
    digest, size = hashlib.sha256(content).hexdigest(), len(content)
    door = fake.uploads.door(place, as_=bob, digest=digest, size=size)

    with pytest.raises(Forbidden):
        fake.uploads.send(door.path, "Basic someone-else", content)
    with pytest.raises(Forbidden):
        fake.uploads.send("/made/up.git/info/lfs/objects/x/1", door.authorization, content)
    assert not await fake.uploads.holds(place, as_=bob, digest=digest, size=size)


async def test_an_object_belongs_to_the_place_it_was_sent_to(fake: FakeAdapters) -> None:
    workspace, task, bob = await _place(fake)
    mine, task_repo = SubmissionPlace(workspace, task), TaskPlace(task)
    content = b"shared bytes"
    digest, size = hashlib.sha256(content).hexdigest(), len(content)

    door = fake.uploads.door(mine, as_=bob, digest=digest, size=size)
    fake.uploads.send(door.path, door.authorization, content)

    assert await fake.uploads.holds(mine, as_=bob, digest=digest, size=size)
    assert not await fake.uploads.holds(task_repo, as_=PLATFORM, digest=digest, size=size)


async def test_the_store_answers_only_about_a_place_that_is_there_and_the_person_is_on(
    fake: FakeAdapters,
) -> None:
    """As Forgejo 17.0.1 does (tests/live/test_forgejo.py)."""
    workspace, task, bob = await _place(fake)
    place = SubmissionPlace(workspace, task)
    note = Note("key-12345678", NOW, 8)
    door = fake.uploads.door(place, as_=bob, digest=hashlib.sha256(b"x").hexdigest(), size=1)

    await fake.workspaces.close_workspace(workspace, [8])
    with pytest.raises(Forbidden):
        await fake.uploads.holds(place, as_=bob, digest="a" * 64, size=1)
    with pytest.raises(Forbidden):
        fake.uploads.send(door.path, door.authorization, b"x")
    with pytest.raises(NotFound):
        await fake.workspaces.record_submission(bob, workspace, task, {"a.py": b"1"}, note)

    await fake.workspaces.delete_submission_place(workspace, task)
    with pytest.raises(NotFound):
        await fake.uploads.holds(place, as_=bob, digest="a" * 64, size=1)
    with pytest.raises(NotFound):
        fake.uploads.send(door.path, door.authorization, b"x")
    with pytest.raises(NotFound):
        await fake.workspaces.record_submission(bob, workspace, task, {"a.py": b"1"}, note)


async def test_the_platform_writes_a_result_and_reads_it_under_a_bound(fake: FakeAdapters) -> None:
    await fake.objects.write("logs/g/1.log", io.BytesIO(b"log"))

    assert await fake.objects.read("logs/g/1.log") == b"log"
    assert await fake.objects.read("logs/g/1.log", max_size=3) == b"log"
    with pytest.raises(Rejected):
        await fake.objects.read("logs/g/1.log", max_size=2)
    with pytest.raises(NotFound):
        await fake.objects.read("logs/g/2.log")


async def test_a_download_of_a_submission_that_is_not_there_is_not_found(
    fake: FakeAdapters,
) -> None:
    workspace, task, bob = await _place(fake)
    made = await fake.workspaces.record_submission(
        bob,
        workspace,
        task,
        {"files/a/x.py": b"1", "submission.json": b"{}"},
        Note("first-key", NOW, 8),
    )
    door = await fake.workspaces.download(bob, made.id, "files/a/x.py")
    assert door.path.endswith(f"?ref={made.version}")

    with pytest.raises(NotFound):
        await fake.workspaces.download(bob, SubmissionId(f"{made.id}9"), "files/a/x.py")

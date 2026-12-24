"""A task's own files downloaded by its organisers through the download door, for
whoever holds a role reaching the task; the bytes never pass through the platform.
"""

import pytest

from tests.services.conftest import (
    Acme,
    Entered,
    make_task,
    opened_as,
    organiser,
    signed_in,
    task_file,
)
from unicon.domain.content import Edit, Uploaded
from unicon.domain.errors import Forbidden, InvalidPath, NotFound
from unicon.domain.identity import AsUser
from unicon.domain.ids import TaskId, VersionId
from unicon.domain.roles import Role, Scope
from unicon.domain.uploads import Door
from unicon.runtime.setup import Setup
from unicon.services import access, files, roles
from unicon.testing import save_task

DATA = b"a test's answer, pretend it is gigabytes\n" * 64
PATH = "data/answer.bin"


async def _uploaded(setup: Setup, acme: Acme, task: TaskId, path: str = PATH) -> None:
    """An upload saved into the task at `path`, the way an organiser's
    browser sends one.
    """
    upload = await task_file(setup, acme, task, path, DATA)
    await save_task(setup, acme.ada, task, {path: Edit(Uploaded(upload), None)}, confirm=True)


async def _version(setup: Setup, acme: Acme, task: TaskId, path: str) -> VersionId:
    """The version a read of the file names, as the page that offers the
    download read it.
    """
    read = await files.read(setup, acme.ada, task, path)
    assert read.version is not None
    return read.version


@pytest.mark.parametrize(
    ("scope", "role"),
    [
        (Scope("acme", "spring", "sum"), Role.OBSERVER),
        (Scope("acme", "spring"), Role.OBSERVER),
        (Scope("acme"), Role.OBSERVER),
        (Scope("acme", "spring"), Role.MANAGER),
    ],
    ids=["task observer", "contest observer", "org observer", "contest manager"],
)
async def test_whoever_holds_a_role_reaching_the_task_downloads_its_files(
    setup: Setup, acme: Acme, entered: Entered, scope: Scope, role: Role
) -> None:
    await _uploaded(setup, acme, entered.task)
    acme.fake.add_user(33, "obi")
    await roles.grant(setup, acme.ada, scope, "obi", role)
    obi = await organiser(setup, acme.fake, 33, Scope("acme", "spring", "sum"))

    typed = await files.download(
        setup,
        obi,
        entered.task,
        "task.yaml",
        await _version(setup, acme, entered.task, "task.yaml"),
    )
    upload = await files.download(
        setup, obi, entered.task, PATH, await _version(setup, acme, entered.task, PATH)
    )
    assert opened_as(acme.fake, "media_door") == [33, 33]

    head = await acme.fake.content.read_file(acme.ada.identity, entered.task, "task.yaml")
    assert await acme.fake.content.fetch(typed) == head.content
    # The upload's own bytes, never the pointer its commit holds.
    assert await acme.fake.content.fetch(upload) == DATA
    assert upload.path.endswith(
        f"/media/{PATH}?ref={await _version(setup, acme, entered.task, PATH)}"
    )


async def test_a_download_reads_the_file_as_it_was_at_the_version_named(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await save_task(
        setup, acme.ada, entered.task, {"notes.txt": Edit(b"first\n", None)}, confirm=True
    )
    first = await _version(setup, acme, entered.task, "notes.txt")
    current = await files.read(setup, acme.ada, entered.task, "notes.txt")
    await save_task(
        setup, acme.ada, entered.task, {"notes.txt": Edit(b"second\n", current.token)}, confirm=True
    )
    second = await _version(setup, acme, entered.task, "notes.txt")

    then = await files.download(setup, acme.ada, entered.task, "notes.txt", first)
    now = await files.download(setup, acme.ada, entered.task, "notes.txt", second)
    at = await files.read(setup, acme.ada, entered.task, "notes.txt", first)

    assert first != second
    assert at.version == first
    assert await acme.fake.content.fetch(then) == b"first\n"
    assert await acme.fake.content.fetch(now) == b"second\n"


async def test_a_contestant_and_a_stranger_reach_no_door(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.add_user(31, "dee")
    stranger = await signed_in(setup, acme.fake, 31)

    version = await _version(setup, acme, entered.task, "task.yaml")

    for user, session in ((8, entered.session), (31, stranger)):
        with pytest.raises(Forbidden):
            await access.organiser_at(setup, session, Role.OBSERVER, "acme", "spring", "sum")
        with pytest.raises(Forbidden):
            await access.organiser(setup, session, Scope("acme", "spring", "sum"), Role.OBSERVER)
        # Let past a guard as if checked, holding no role, the download
        # refuses them itself.
        unchecked = access.Organiser(
            acme.fake.users[user],
            (),
            Scope("acme", "spring", "sum"),
            Role.OBSERVER,
            AsUser(user, acme.fake.mint(user)),
        )
        with pytest.raises(Forbidden):
            await files.download(setup, unchecked, entered.task, "task.yaml", version)
    assert acme.fake.calls_to("media_door") == []


async def test_a_role_at_another_task_opens_no_door_to_this_one(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    other = await make_task(setup, acme, "other")
    acme.fake.add_user(33, "obi")
    await roles.grant(setup, acme.ada, Scope("acme", "spring", "other"), "obi", Role.MANAGER)
    obi = await organiser(setup, acme.fake, 33, Scope("acme", "spring", "other"))
    version = await _version(setup, acme, entered.task, "task.yaml")

    with pytest.raises(Forbidden):
        await files.download(setup, obi, entered.task, "task.yaml", version)
    assert acme.fake.calls_to("media_door") == []
    # The same role opens the door to its own task's file.
    own = await files.download(
        setup, obi, other, "task.yaml", await _version(setup, acme, other, "task.yaml")
    )
    assert [call.arguments["place"] for call in acme.fake.calls_to("media_door")] == [other]
    assert own.path


@pytest.mark.parametrize(
    "path",
    ["", "../sum/task.yaml", "tests/../task.yaml", "tests//1", "/task.yaml", "a%2Fb", "a?b"],
    ids=["empty", "up", "up inside", "empty part", "absolute", "escaped", "a query"],
)
async def test_a_path_that_is_not_plain_opens_no_door(
    setup: Setup, acme: Acme, entered: Entered, path: str
) -> None:
    version = await _version(setup, acme, entered.task, "task.yaml")

    with pytest.raises(InvalidPath):
        await files.download(setup, acme.ada, entered.task, path, version)
    assert acme.fake.calls_to("media_door") == []


@pytest.mark.parametrize(
    "version",
    ["main", "HEAD", "published/1", "0123abc", "A" * 40, "0" * 41, "0" * 39, ""],
    ids=["a branch", "head", "a publication", "short", "upper case", "41", "39", "empty"],
)
async def test_a_version_that_is_not_a_commits_id_opens_no_door(
    setup: Setup, acme: Acme, entered: Entered, version: str
) -> None:
    # The git host's `ref` would read a name as a branch or a tag first.
    with pytest.raises(NotFound):
        await files.download(setup, acme.ada, entered.task, "task.yaml", VersionId(version))
    assert acme.fake.calls_to("media_door") == []


async def test_a_file_or_a_version_the_task_does_not_have_is_the_git_hosts_refusal(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    version = await _version(setup, acme, entered.task, "task.yaml")
    missing = await files.download(setup, acme.ada, entered.task, "nothing.txt", version)
    elsewhere = await files.download(
        setup, acme.ada, entered.task, "task.yaml", VersionId("f" * 40)
    )

    for door in (missing, elsewhere):
        with pytest.raises(NotFound):
            await acme.fake.content.fetch(door)


async def test_a_door_is_read_with_its_own_credential_only(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    version = await _version(setup, acme, entered.task, "task.yaml")
    door = await files.download(setup, acme.ada, entered.task, "task.yaml", version)

    with pytest.raises(Forbidden):
        await acme.fake.content.fetch(Door(door.path, "fake another"))

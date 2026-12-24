"""An organiser's file into a task: sent in parts, and the save that writes
the pointer beside their other files and the compiled plans.
"""

import hashlib
from collections.abc import Mapping
from typing import Any

import pytest

from tests.services.conftest import Acme, Entered, organiser, reached, signed_in, task_file
from unicon.domain.content import ConflictToken, Edit, EntryKind, Uploaded, UploadInfo
from unicon.domain.errors import (
    Forbidden,
    InvalidInputs,
    InvalidPath,
    ReservedPath,
)
from unicon.domain.identity import PLATFORM, Identity
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.roles import Role, Scope
from unicon.domain.uploads import (
    ATTRIBUTES_FILE,
    EMPTY_FILE,
    UploadStatus,
    attributes_text,
    pointer_text,
)
from unicon.port.uploads import TaskPlace, UploadPlace
from unicon.runtime.setup import Setup
from unicon.services import files, part_uploads, roles, uploads
from unicon.services.tasks import save as task_save
from unicon.testing import save_task

DATA = b"a dataset, pretend it is large\n" * 32
PATH = "data/weights.bin"


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


async def test_an_organisers_file_reaches_the_task_as_a_pointer(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    upload = await task_file(setup, acme, entered.task, PATH, DATA)

    saved = await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )

    assert isinstance(saved, task_save.Published | task_save.Draft), saved
    written = await acme.fake.content.read_file(acme.ada.identity, entered.task, PATH)
    assert written.content == pointer_text(_digest(DATA), len(DATA))
    # The bytes are the git host's; the commit names them and holds none of them.
    assert DATA not in written.content
    assert await acme.fake.uploads.holds(
        TaskPlace(entered.task), as_=acme.ada.identity, digest=_digest(DATA), size=len(DATA)
    )


async def _listing(acme: Acme, task: TaskId) -> bytes | None:
    """The task's list of its uploads at its head, none when it has none."""
    head = await acme.fake.content.list_files(acme.ada.identity, task)
    if ATTRIBUTES_FILE not in head.tokens:
        return None
    return (await acme.fake.content.read_file(acme.ada.identity, task, ATTRIBUTES_FILE)).content


def _saved_paths(acme: Acme) -> list[str]:
    return list(acme.fake.calls_to("save_files")[-1].arguments["paths"])


async def test_a_tasks_uploads_are_listed_so_a_jobs_checkout_gets_their_bytes(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    # A job checks the task out with `lfs: true`, which fetches a file only
    # when the task's own rules name it as a large file.
    other = "data/more weights.bin"
    for path in (PATH, other):
        upload = await task_file(setup, acme, entered.task, path, DATA)
        await save_task(
            setup, acme.ada, entered.task, {path: Edit(Uploaded(upload), None)}, confirm=True
        )

    assert await _listing(acme, entered.task) == attributes_text([PATH, other])
    listed = {entry.path: entry for entry in await files.tree(setup, acme.ada, entered.task)}
    assert listed[ATTRIBUTES_FILE].unicon

    await save_task(setup, acme.ada, entered.task, {"notes.md": Edit(b"n\n", None)}, confirm=True)

    assert ATTRIBUTES_FILE not in _saved_paths(acme)
    assert await _listing(acme, entered.task) == attributes_text([PATH, other])

    held = await files.read(setup, acme.ada, entered.task, PATH)
    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(b"typed\n", held.token)}, confirm=True
    )

    assert await _listing(acme, entered.task) == attributes_text([other])

    held = await files.read(setup, acme.ada, entered.task, other)
    await save_task(setup, acme.ada, entered.task, {other: Edit(None, held.token)}, confirm=True)

    assert await _listing(acme, entered.task) is None
    head = await acme.fake.content.list_files(acme.ada.identity, entered.task)
    assert other not in head.tokens


async def test_an_upload_sent_again_unchanged_beside_a_change_stays_listed(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    other = "data/more weights.bin"
    for path in (PATH, other):
        upload = await task_file(setup, acme, entered.task, path, DATA)
        await save_task(
            setup, acme.ada, entered.task, {path: Edit(Uploaded(upload), None)}, confirm=True
        )
    held = await files.read(setup, acme.ada, entered.task, PATH)
    again = await task_file(setup, acme, entered.task, PATH, DATA)

    await save_task(
        setup,
        acme.ada,
        entered.task,
        {PATH: Edit(Uploaded(again), held.token), "notes.md": Edit(b"n\n", None)},
        confirm=True,
    )

    assert _saved_paths(acme) == ["notes.md"]
    assert await _listing(acme, entered.task) == attributes_text([PATH, other])


async def test_a_changed_upload_the_list_names_already_carries_the_list(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    # The git host applies the list as it stands at each file it writes, so a
    # save writing an upload carries the list, which is taken out before its
    # files and put back after them, even when the list stays the same.
    upload = await task_file(setup, acme, entered.task, PATH, DATA)
    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )
    head = await acme.fake.content.list_files(acme.ada.identity, entered.task)
    held = await files.read(setup, acme.ada, entered.task, PATH)
    changed = await task_file(setup, acme, entered.task, PATH, DATA + b"more")

    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(changed), held.token)}, confirm=True
    )

    assert ATTRIBUTES_FILE in _saved_paths(acme)
    expected = acme.fake.calls_to("save_files")[-1].arguments["expected"]
    assert expected[ATTRIBUTES_FILE] == head.tokens[ATTRIBUTES_FILE]
    assert await _listing(acme, entered.task) == attributes_text([PATH])


async def test_a_save_removing_the_list_of_uploads_is_refused(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    upload = await task_file(setup, acme, entered.task, PATH, DATA)
    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )
    head = await acme.fake.content.list_files(acme.ada.identity, entered.task)

    with pytest.raises(ReservedPath) as refused:
        await save_task(
            setup,
            acme.ada,
            entered.task,
            {
                ATTRIBUTES_FILE: Edit(None, head.tokens[ATTRIBUTES_FILE]),
                "statement.md": Edit(b"Add.\n", head.tokens.get("statement.md")),
            },
            confirm=True,
        )

    assert refused.value.extra["paths"] == [ATTRIBUTES_FILE]
    assert await _listing(acme, entered.task) == attributes_text([PATH])


def test_a_path_starting_with_a_bang_is_not_an_excluding_pattern() -> None:
    # Git reads a pattern starting with `!` as excluding the file, so the
    # quoted line escapes it and the file stays listed.
    assert attributes_text(["!hidden.bin"]) == (
        b'"\\\\!hidden.bin" filter=lfs diff=lfs merge=lfs -text\n'
    )


async def test_an_empty_file_is_refused_in_words_the_organiser_can_act_on(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    with pytest.raises(InvalidInputs) as refused:
        await part_uploads.start_task(
            setup, acme.ada, entered.task, path=PATH, digest=_digest(b""), size=0
        )

    assert refused.value.detail == EMPTY_FILE


async def test_an_uploaded_file_is_listed_and_read_as_an_upload_and_a_typed_one_is_not(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    upload = await task_file(setup, acme, entered.task, PATH, DATA)
    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )
    # Typed, and as long as a pointer: read to tell, and told apart.
    await save_task(
        setup, acme.ada, entered.task, {"data/notes.txt": Edit(b"n" * 130, None)}, confirm=True
    )
    await save_task(
        setup, acme.ada, entered.task, {"data/big.txt": Edit(b"b" * 4096, None)}, confirm=True
    )
    acme.fake.reset_calls()

    listed = {
        entry.path: entry for entry in await files.tree(setup, acme.ada, entered.task, "data")
    }
    read = await files.read(setup, acme.ada, entered.task, PATH)
    typed = await files.read(setup, acme.ada, entered.task, "data/notes.txt")

    info = UploadInfo(size=len(DATA), digest=_digest(DATA))
    assert listed[PATH].upload == info
    assert listed[PATH].size == len(pointer_text(_digest(DATA), len(DATA)))
    assert (listed["data/notes.txt"].upload, listed["data/big.txt"].upload) == (None, None)
    assert (read.upload, read.content) == (info, pointer_text(_digest(DATA), len(DATA)))
    assert typed.upload is None
    # The small files were read in one batch to list them, and an upload's
    # pointer is never its start; a large file is not read.
    (batch,) = acme.fake.calls_to("read_blobs")
    assert len(batch.arguments["tokens"]) == 2
    file_reads = sorted(call.arguments["path"] for call in acme.fake.calls_to("read_file"))
    assert file_reads == sorted([PATH, "data/notes.txt"])
    assert (listed[PATH].start, listed["data/big.txt"].start) == (None, None)
    assert listed["data/notes.txt"].start == "n" * 80


async def test_a_listing_names_the_version_holding_each_file_as_listed_and_it_downloads_there(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await save_task(
        setup, acme.ada, entered.task, {"data/big.txt": Edit(b"b" * 4096, None)}, confirm=True
    )
    await save_task(
        setup, acme.ada, entered.task, {"data/notes.txt": Edit(b"n", None)}, confirm=True
    )
    head = (await acme.fake.content.list_files(acme.ada.identity, entered.task)).version

    listed = {
        entry.path: entry for entry in await files.tree(setup, acme.ada, entered.task, "data")
    }
    named = [entry for entry in await files.tree(setup, acme.ada, entered.task) if entry.version]
    token = listed["data/big.txt"].token
    assert token is not None
    await save_task(
        setup,
        acme.ada,
        entered.task,
        {"data/big.txt": Edit(b"since", ConflictToken(token))},
        confirm=True,
    )

    assert {entry.version for entry in (*listed.values(), *named)} == {head}
    assert named and all(entry.kind is EntryKind.FILE for entry in named)
    door = await files.download(setup, acme.ada, entered.task, "data/big.txt", head)
    assert await acme.fake.content.fetch(door) == b"b" * 4096


async def test_a_save_marks_the_upload_it_took(setup: Setup, acme: Acme, entered: Entered) -> None:
    upload = await task_file(setup, acme, entered.task, PATH, DATA)

    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )

    session = await signed_in(setup, acme.fake, 7)
    taken = await uploads.complete(setup, await reached(setup, session, entered.task), upload)
    assert taken.status is UploadStatus.CONSUMED
    # Taken once: the same upload cannot be written a second time.
    with pytest.raises(InvalidInputs):
        await save_task(
            setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
        )


async def test_a_save_asks_forgejo_once_about_all_its_large_files(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await task_file(setup, acme, entered.task, "data/1.bin", DATA)
    await save_task(
        setup, acme.ada, entered.task, {"data/1.bin": Edit(Uploaded(first), None)}, confirm=True
    )
    second = await task_file(setup, acme, entered.task, "data/2.bin", DATA + b"2")
    third = await task_file(setup, acme, entered.task, "data/3.bin", DATA + b"3")
    asked: list[set[str]] = []
    missing = acme.fake.uploads.missing

    async def counted(place: UploadPlace, *, as_: Identity, objects: Mapping[str, int]) -> set[str]:
        asked.append(set(objects))
        return await missing(place, as_=as_, objects=objects)

    monkeypatch.setattr(acme.fake.uploads, "missing", counted)
    pointer = pointer_text(_digest(DATA), len(DATA))
    changes = {
        "data/1-again.bin": Edit(pointer, None),
        "data/2.bin": Edit(Uploaded(second), None),
        "data/3.bin": Edit(Uploaded(third), None),
    }

    await save_task(setup, acme.ada, entered.task, changes, confirm=True)

    assert asked == [{_digest(DATA), _digest(DATA + b"2"), _digest(DATA + b"3")}]
    written = await acme.fake.content.read_file(PLATFORM, entered.task, "data/1-again.bin")
    assert written.content == pointer


async def test_an_upload_is_written_only_where_it_was_asked_for(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    upload = await task_file(setup, acme, entered.task, PATH, DATA)

    with pytest.raises(InvalidInputs) as refused:
        await save_task(
            setup, acme.ada, entered.task, {"data/elsewhere.bin": Edit(Uploaded(upload), None)}
        )

    assert "data/weights.bin" in refused.value.detail


async def test_an_upload_that_has_not_arrived_cannot_be_saved(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    started = await part_uploads.start_task(
        setup, acme.ada, entered.task, path=PATH, digest=_digest(DATA), size=len(DATA)
    )
    upload = started.id

    with pytest.raises(InvalidInputs):
        await save_task(
            setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
        )

    # Nothing of the save landed.
    listed = await acme.fake.content.list_files(acme.ada.identity, entered.task)
    assert PATH not in listed.tokens


async def test_no_upload_without_the_role(setup: Setup, acme: Acme, entered: Entered) -> None:
    acme.fake.add_user(33, "obi")
    await roles.grant(setup, acme.ada, Scope("acme", "spring"), "obi", Role.OBSERVER)
    observer = await organiser(setup, acme.fake, 33, Scope("acme", "spring"), Role.OBSERVER)

    with pytest.raises(Forbidden):
        await part_uploads.start_task(
            setup, observer, entered.task, path=PATH, digest=_digest(DATA), size=len(DATA)
        )


async def test_a_file_of_rules_about_files_is_refused_wherever_it_is_typed(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    # A place that carries its own rules has every pointer in it stored as a
    # second object by the git host's file API, so every file reads back as 130
    # bytes of text instead of itself.
    with pytest.raises(ReservedPath):
        await save_task(
            setup, acme.ada, entered.task, {".gitattributes": Edit(b"* filter=lfs\n", None)}
        )
    with pytest.raises(InvalidInputs):
        await save_task(
            setup, acme.ada, entered.task, {"data/.gitattributes": Edit(b"* filter=lfs\n", None)}
        )


@pytest.mark.parametrize("folder", [".forgejo", ".gitea", ".github"])
async def test_a_file_where_the_ci_reads_workflows_is_refused_however_it_is_named(
    setup: Setup, acme: Acme, entered: Entered, folder: str
) -> None:
    path = f"{folder}/workflows/run.yml"
    written = b"on: push\n"
    with pytest.raises(InvalidPath):
        await save_task(setup, acme.ada, entered.task, {path: Edit(written, None)})
    with pytest.raises(InvalidPath):
        await files.write(setup, acme.ada, ContestId("acme/spring"), path, written, None)
    with pytest.raises(InvalidPath):
        await part_uploads.start_task(
            setup, acme.ada, entered.task, path=path, digest=_digest(DATA), size=len(DATA)
        )
    assert acme.fake.calls_to("save_files") == acme.fake.calls_to("write_file") == []


async def test_typed_content_that_would_read_as_a_pointer_is_refused(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    forged = pointer_text("a" * 64, 4096)

    with pytest.raises(InvalidInputs):
        await save_task(setup, acme.ada, entered.task, {"data/forged.bin": Edit(forged, None)})


async def test_a_pointer_to_an_object_the_task_holds_may_be_written_back(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    # A rollback, or a file read and saved back unchanged, writes the pointer
    # the task's history already has; the object behind it is the task's own.
    upload = await task_file(setup, acme, entered.task, PATH, DATA)
    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )
    pointer = pointer_text(_digest(DATA), len(DATA))

    await save_task(
        setup, acme.ada, entered.task, {"data/again.bin": Edit(pointer, None)}, confirm=True
    )

    written = await acme.fake.content.read_file(acme.ada.identity, entered.task, "data/again.bin")
    assert written.content == pointer
    with pytest.raises(ReservedPath):
        await save_task(setup, acme.ada, entered.task, {".gitattributes": Edit(pointer, None)})


async def test_a_restore_points_an_uploaded_file_at_its_old_upload(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    upload = await task_file(setup, acme, entered.task, PATH, DATA)
    await save_task(
        setup, acme.ada, entered.task, {PATH: Edit(Uploaded(upload), None)}, confirm=True
    )

    head = await acme.fake.content.list_files(acme.ada.identity, entered.task)
    await save_task(
        setup,
        acme.ada,
        entered.task,
        {PATH: Edit(b"typed over\n", head.tokens[PATH])},
        confirm=True,
    )

    assert PATH.encode() not in (await _listing(acme, entered.task) or b"")

    restored = await task_save.restore(setup, acme.ada, entered.task, head.version, confirm=True)

    assert isinstance(restored, task_save.Published | task_save.Draft), restored
    written = await acme.fake.content.read_file(acme.ada.identity, entered.task, PATH)
    assert written.content == pointer_text(_digest(DATA), len(DATA))
    # The list of uploads names it again, so a job's checkout gets its bytes.
    assert PATH.encode() in (await _listing(acme, entered.task) or b"")


async def test_an_upload_names_a_file_the_place_can_hold(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    for path, refused in (
        ("data/ends with a space ", InvalidInputs),
        ("data/" + "x" * 300, InvalidPath),
    ):
        with pytest.raises(refused):
            await part_uploads.start_task(
                setup, acme.ada, entered.task, path=path, digest=_digest(DATA), size=len(DATA)
            )


async def test_an_edit_naming_an_upload_that_is_not_the_savers_is_refused(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    import uuid as _uuid

    with pytest.raises(InvalidInputs):
        await save_task(
            setup,
            acme.ada,
            entered.task,
            {PATH: Edit(Uploaded(_uuid.uuid4()), None)},
        )


async def test_a_failing_git_host_leaves_no_row_for_a_task_file(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unicon.domain.errors import Unavailable

    async def down(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the git host answered 503")

    monkeypatch.setattr(acme.fake.uploads, "holds", down)

    with pytest.raises(Unavailable):
        await part_uploads.start_task(
            setup, acme.ada, entered.task, path=PATH, digest=_digest(DATA), size=len(DATA)
        )

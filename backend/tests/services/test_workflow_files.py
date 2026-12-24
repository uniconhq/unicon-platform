import pytest

from tests.services.conftest import Acme, opened_as, signed_in, workflow_file
from tests.services.test_workflow_editing import _own
from unicon.domain.content import Edit, Uploaded
from unicon.domain.errors import Conflict, Forbidden, InvalidInputs, NotFound
from unicon.domain.ids import WorkflowId
from unicon.domain.roles import Role, Scope
from unicon.runtime.setup import Setup
from unicon.services import part_uploads, workflows


async def test_files_are_uploaded_saved_together_and_frozen(setup: Setup, acme: Acme) -> None:
    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    content = b"print(42)\n"
    upload = await workflow_file(setup, acme.fake, bob, "bob/tuned", "scorer/main.py", content)
    saved = await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes={"scorer/main.py": Edit(Uploaded(upload))},
    )
    entries = await workflows.files(setup, bob, "bob", "tuned", "scorer")
    assert [(e.path, e.upload.size if e.upload else None) for e in entries] == [
        ("scorer/main.py", len(content))
    ]
    await workflows.create_version(
        setup, bob, "bob", "tuned", "v1", saved.token, revision=saved.revision
    )
    file = await workflows.read_file(setup, bob, "bob", "tuned", "scorer/main.py")
    await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        saved.request,
        saved.token,
        changes={"scorer/main.py": Edit(None, file.token)},
    )
    assert await workflows.files(setup, bob, "bob", "tuned", "scorer") == ()
    repo = acme.fake.state.repos[("bob", "tuned.workflow")]
    assert "scorer/main.py" in acme.fake.state.files_at(repo, repo.versions["v1"])
    with pytest.raises(Conflict):
        await workflows.create_version(
            setup, bob, "bob", "tuned", "v2", saved.token, revision=saved.revision
        )


async def test_file_changes_conflict_atomically_and_need_write_access(
    setup: Setup, acme: Acme
) -> None:
    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    saved = await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes={"scorer/main.py": Edit(b"first")},
    )
    with pytest.raises(Conflict):
        await workflows.save(
            setup,
            bob,
            "bob",
            "tuned",
            saved.request | {"description": "change"},
            saved.token,
            changes={"scorer/main.py": Edit(b"second")},
        )
    assert (await workflows.read_draft(setup, bob, "bob", "tuned")) == saved
    with pytest.raises(InvalidInputs):
        await workflows.save(
            setup,
            bob,
            "bob",
            "tuned",
            saved.request,
            saved.token,
            changes={"scorer/main.py": Edit(None)},
        )
    ada = await signed_in(setup, acme.fake, 7)
    with pytest.raises(Forbidden):
        await workflows.start_part_file(
            setup, ada, "bob", "tuned", path="x", digest="0" * 64, size=1
        )
    with pytest.raises(Forbidden):
        await workflows.files(setup, ada, "bob", "tuned", "")


async def test_a_former_manager_cannot_go_on_with_an_upload(setup: Setup, acme: Acme) -> None:
    ada = await signed_in(setup, acme.fake, 7)
    await workflows.create(setup, ada, "acme", "tuned")
    await acme.fake.orgs.grant_role(8, Scope("acme"), Role.MANAGER)
    bob = await signed_in(setup, acme.fake, 8)
    await workflows.start_part_file(setup, bob, "acme", "tuned", path="x", digest="0" * 64, size=1)
    await workflows.transfer_place(setup, bob, "acme", "tuned")

    await acme.fake.orgs.revoke_role(8, Scope("acme"), Role.MANAGER)

    with pytest.raises(Forbidden):
        await workflows.transfer_place(setup, bob, "acme", "tuned")


async def test_uploaded_manifests_are_checked_as_bytes(setup: Setup, acme: Acme) -> None:
    from unicon.domain.ci_files.main_file import MAIN_FILE
    from unicon.domain.workflow_definition import VALUES_FILE
    from unicon.port.uploads import WorkflowPlace
    from unicon.testing import CLASSIC

    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    place = WorkflowPlace(WorkflowId("bob/tuned"))
    changes = {}
    for path, content in CLASSIC.items():
        if path in (MAIN_FILE, VALUES_FILE):
            continue
        digest, size = acme.fake.uploads.put(place, content)
        transfer = await workflows.start_part_file(
            setup, bob, "bob", "tuned", path=path, digest=digest, size=size
        )
        assert transfer.status == "stored"
        try:
            current = await workflows.read_file(setup, bob, "bob", "tuned", path)
            token = current.token
        except NotFound:
            token = None
        changes[path] = Edit(Uploaded(transfer.id), token)
    saved = await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes=changes,
    )
    assert (
        await workflows.create_version(
            setup, bob, "bob", "tuned", "v1", saved.token, revision=saved.revision
        )
        == "v1"
    )


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        ".git/config",
        "scorer/.gitattributes",
        ".forgejo/workflows/a.yml",
        ".gitea/workflows/a.yml",
        ".github/workflows/a.yml",
    ],
)
async def test_reserved_file_paths_are_refused(setup: Setup, acme: Acme, path: str) -> None:
    from unicon.domain.errors import InvalidPath

    bob = await _own(setup, acme)
    with pytest.raises((InvalidInputs, InvalidPath)):
        await workflows.start_part_file(
            setup, bob, "bob", "tuned", path=path, digest="0" * 64, size=1
        )


async def test_the_files_unicon_writes_are_listed_marked(setup: Setup, acme: Acme) -> None:
    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes={"scorer/values.yaml": Edit(b"a: 1\n")},
    )

    top = await workflows.files(setup, bob, "bob", "tuned", "")
    inner = await workflows.files(setup, bob, "bob", "tuned", "scorer")

    assert {entry.path for entry in (*top, *inner) if entry.unicon} == {".forgejo", "values.yaml"}
    assert [entry.path for entry in inner] == ["scorer/values.yaml"]


async def test_a_save_into_a_folder_the_ci_reads_is_refused(setup: Setup, acme: Acme) -> None:
    from unicon.domain.errors import InvalidPath

    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    for folder in (".forgejo", ".gitea", ".github"):
        with pytest.raises(InvalidPath):
            await workflows.save(
                setup,
                bob,
                "bob",
                "tuned",
                draft.request,
                draft.token,
                changes={f"{folder}/workflows/run.yml": Edit(b"on: push\n")},
            )


async def test_an_upload_is_for_one_person_workflow_and_path(setup: Setup, acme: Acme) -> None:
    from unicon.port.uploads import WorkflowPlace

    bob = await _own(setup, acme)
    digest, size = acme.fake.uploads.put(WorkflowPlace(WorkflowId("bob/tuned")), b"hello")
    transfer = await workflows.start_part_file(
        setup, bob, "bob", "tuned", path="x", digest=digest, size=size
    )
    upload = transfer.id
    await workflows.create(setup, bob, "bob", "other")
    with pytest.raises(NotFound):
        await part_uploads.read(setup, bob, upload, place=WorkflowPlace(WorkflowId("bob/other")))
    other = await workflows.read_draft(setup, bob, "bob", "other")
    assert other is not None
    with pytest.raises(InvalidInputs):
        await workflows.save(
            setup,
            bob,
            "bob",
            "other",
            other.request,
            other.token,
            changes={"x": Edit(Uploaded(upload))},
        )
    ada = await signed_in(setup, acme.fake, 7)
    with pytest.raises(NotFound):
        await part_uploads.read(setup, ada, upload)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    with pytest.raises(InvalidInputs):
        await workflows.save(
            setup,
            bob,
            "bob",
            "tuned",
            draft.request,
            draft.token,
            changes={"y": Edit(Uploaded(upload))},
        )
    await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes={"x": Edit(Uploaded(upload))},
    )


async def test_a_versions_files_are_listed_and_downloaded_by_whoever_reads_it(
    setup: Setup, acme: Acme
) -> None:
    from unicon.domain.content import EntryKind
    from unicon.domain.errors import InvalidPath

    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    content = b"print(42)\n"
    upload = await workflow_file(setup, acme.fake, bob, "bob/tuned", "scorer/main.py", content)
    saved = await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes={"scorer/main.py": Edit(Uploaded(upload)), "tests/1.in": Edit(b"1 2\n")},
    )
    await workflows.create_version(
        setup, bob, "bob", "tuned", "v1", saved.token, revision=saved.revision
    )
    await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        saved.request,
        saved.token,
        changes={"tests/2.in": Edit(b"3 4\n")},
    )

    # What the version was frozen with, not what the draft holds since.
    listed = await workflows.version_files(setup, bob, "bob/tuned@v1", "tests")
    assert [(entry.path, entry.kind) for entry in listed] == [("tests/1.in", EntryKind.FILE)]
    [scorer] = await workflows.version_files(setup, bob, "bob/tuned@v1", "scorer")
    assert scorer.upload is not None and scorer.upload.size == len(content)
    opened = await workflows.version_download(setup, bob, "bob/tuned@v1", "scorer/main.py")
    assert await acme.fake.workflows.fetch(opened) == content

    ada = await signed_in(setup, acme.fake, 7)
    assert [
        entry.path for entry in await workflows.version_files(setup, ada, "bob/tuned@v1", "tests")
    ] == ["tests/1.in"]
    opened = await workflows.version_download(setup, ada, "bob/tuned@v1", "tests/1.in")
    assert await acme.fake.workflows.fetch(opened) == b"1 2\n"
    assert opened_as(acme.fake, "workflow_media_door") == [bob.user_id, ada.user_id]

    with pytest.raises(NotFound):
        await workflows.version_files(setup, ada, "bob/tuned@v2", "")
    with pytest.raises(InvalidPath):
        await workflows.version_download(setup, ada, "bob/tuned@v1", "../secret")


async def test_a_drafts_file_is_downloaded_by_whoever_may_change_the_workflow(
    setup: Setup, acme: Acme
) -> None:
    from unicon.domain.errors import InvalidPath

    bob = await _own(setup, acme)
    draft = await workflows.read_draft(setup, bob, "bob", "tuned")
    assert draft is not None
    saved = await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        draft.request,
        draft.token,
        changes={"tests/1.in": Edit(b"1 2\n")},
    )
    await workflows.create_version(
        setup, bob, "bob", "tuned", "v1", saved.token, revision=saved.revision
    )
    await workflows.save(
        setup,
        bob,
        "bob",
        "tuned",
        saved.request,
        saved.token,
        changes={"tests/2.in": Edit(b"3 4\n")},
    )

    # The draft as it stands, with what it holds since the version.
    opened = await workflows.draft_download(setup, bob, "bob", "tuned", "tests/2.in")
    assert await acme.fake.workflows.fetch(opened) == b"3 4\n"
    assert opened_as(acme.fake, "workflow_media_door") == [bob.user_id]
    with pytest.raises(InvalidPath):
        await workflows.draft_download(setup, bob, "bob", "tuned", "../secret")

    # Reading the workflow is not enough: its draft is its writers'.
    ada = await signed_in(setup, acme.fake, 7)
    with pytest.raises(Forbidden):
        await workflows.draft_download(setup, ada, "bob", "tuned", "tests/1.in")

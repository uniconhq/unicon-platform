import pytest

from tests.services.conftest import Acme, publish, signed_in, workflow_file
from unicon.domain.content import Edit
from unicon.domain.errors import Forbidden
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.ids import TaskId
from unicon.domain.uploads import pointer_text
from unicon.domain.workflow_definition import parse_workflow_ref
from unicon.runtime.setup import Setup
from unicon.services import workflows
from unicon.services.tasks.save import Draft, Preparing, Published
from unicon.services.tasks.workflow_form import workflow_form
from unicon.services.workflows.versions import README_PREFIX
from unicon.testing import CLASSIC, head_request, save_task


async def _choose(
    setup: Setup, acme: Acme, task: TaskId, old: bytes, new: bytes, **options: bool
) -> Published | Draft | Preparing:
    """ada's save of the task's request with its workflow `old` made `new`."""
    head = await acme.fake.content.list_files(PLATFORM, task)
    text = (await head_request(setup, task)).replace(old, new)
    edit = Edit(text, head.tokens["task.yaml"])
    return await save_task(setup, acme.ada, task, {"task.yaml": edit}, **options)


async def test_search_finds_other_peoples_readme(setup: Setup, acme: Acme) -> None:
    ada = await signed_in(setup, acme.fake, 7)
    bob = await signed_in(setup, acme.fake, 8)
    as_ = AsUser(7, acme.fake.mint(7))
    await acme.fake.workflows.create_workflow(
        as_, "ada", "public", {**CLASSIC, "README.md": b"# Title\n\nFind **needle** here.\n"}
    )
    await workflows.create_version(setup, ada, "ada", "public", "v1")
    page = await workflows.search(setup, bob, "needle")
    assert [(item.owner, item.name) for item in page.items] == [("ada", "public")]
    assert page.items[0].description == "Find needle here."
    assert not page.items[0].editable
    assert not (await workflows.search(setup, bob, "needle", scope="mine")).items
    assert [
        item.name for item in (await workflows.search(setup, ada, "needle", scope="mine")).items
    ] == ["public"]


async def test_search_pages_empty_queries_and_short_filtered_word_pages(
    setup: Setup, acme: Acme
) -> None:
    bob = await signed_in(setup, acme.fake, 8)
    for number in range(21):
        await workflows.create(setup, bob, "bob", f"find-{number}")
    first = await workflows.search(setup, bob, scope="mine")
    assert len(first.items) == 20 and first.next == 2
    second = await workflows.search(setup, bob, scope="mine", page=2)
    assert len(second.items) == 1 and second.next is None
    repo = acme.fake.state.repo("bob", "find-20.workflow")
    repo.marked = None
    short = await workflows.search(setup, bob, "find-", scope="mine")
    assert len(short.items) == 19 and short.next == 2


async def test_description_backfill_uses_newest_readme_and_keeps_description_without_one(
    setup: Setup, acme: Acme
) -> None:
    bob = await signed_in(setup, acme.fake, 8)
    as_ = AsUser(8, acme.fake.mint(8))
    workflow = await acme.fake.workflows.create_workflow(as_, "bob", "tuned", CLASSIC)
    await workflows.create_version(setup, bob, "bob", "tuned", "v1")
    repo = acme.fake.state.repo("bob", "tuned.workflow")
    acme.fake.state.commit(repo, {"README.md": b"# New title\n\nNew **words**.\n"}, "README", 8)
    await acme.fake.workflows.create_workflow_version(as_, workflow, "v2")
    await workflows.describe_workflows(setup)
    assert (await acme.fake.workflows.describe_workflow(as_, workflow)).description == "New words."
    acme.fake.state.commit(repo, {"README.md": None}, "Remove README", 8)
    await workflows.create_version(setup, bob, "bob", "tuned", "v3")
    assert repo.description == "New words."


async def test_withdrawn_pin_keeps_published_task_and_refuses_new_use_then_undoes(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    ada = await signed_in(setup, acme.fake, 7)
    as_ = AsUser(7, acme.fake.mint(7))
    await acme.fake.workflows.create_workflow(as_, "acme", "tuned", CLASSIC)
    for version in ("v1", "v2"):
        repo = acme.fake.state.repos[("acme", "tuned.workflow")]
        acme.fake.state.commit(repo, {"notes.md": version.encode()}, "Write notes", 7)
        await workflows.create_version(setup, ada, "acme", "tuned", version)
    await _choose(setup, acme, sum_task, b"unicon/classic@v6", b"acme/tuned@v1", keep_as_draft=True)
    await publish(setup, acme, sum_task)
    await workflows.yank(setup, ada, "acme", "tuned", "v1", "Use the fixed checker")
    assert isinstance(await publish(setup, acme, sum_task), Published)
    form = await workflow_form(setup, acme.ada, sum_task)
    assert form.yanked is not None and form.yanked.reason == "Use the fixed checker"
    await workflows.yank(setup, ada, "acme", "tuned", "v2", "Also withdrawn")
    async with setup.unit_of_work() as ctx:
        assert await workflows.newer_version(ctx, as_, parse_workflow_ref("acme/tuned@v1")) is None
    answer = await _choose(setup, acme, sum_task, b"acme/tuned@v1", b"acme/tuned@v2", confirm=True)
    assert isinstance(answer, Draft)
    assert any("Also withdrawn" in error["message"] for error in answer.errors)
    await workflows.unyank(setup, ada, "acme", "tuned", "v2")
    async with setup.unit_of_work() as ctx:
        assert await workflows.newer_version(ctx, as_, parse_workflow_ref("acme/tuned@v1")) == "v2"
    assert isinstance(await publish(setup, acme, sum_task), Published)
    bob = await signed_in(setup, acme.fake, 8)
    with pytest.raises(Forbidden):
        await workflows.yank(setup, bob, "acme", "tuned", "v2", "Not mine")
    page = await workflows.search(setup, ada, scope="orgs")
    selected = next(item for item in page.items if item.name == "tuned")
    assert selected.yanked["v1"].by == 7
    assert "v2" not in selected.yanked


async def test_an_uploaded_readme_supplies_version_and_backfill_descriptions(
    setup: Setup, acme: Acme
) -> None:
    from unicon.domain.content import Uploaded

    bob = await signed_in(setup, acme.fake, 8)
    as_ = AsUser(8, acme.fake.mint(8))
    await acme.fake.workflows.create_workflow(as_, "bob", "readme", CLASSIC)
    content = b"# Uploaded\n\nFind **uploaded words** here.\n"
    upload = await workflow_file(setup, acme.fake, bob, "bob/readme", "README.md", content)
    draft = await workflows.read_draft(setup, bob, "bob", "readme")
    await workflows.save(
        setup,
        bob,
        "bob",
        "readme",
        draft.request,
        draft.token,
        changes={
            "README.md": Edit(
                Uploaded(upload),
                (await workflows.read_file(setup, bob, "bob", "readme", "README.md")).token,
            )
        },
    )
    await workflows.create_version(setup, bob, "bob", "readme", "v1")
    repo = acme.fake.state.repo("bob", "readme.workflow")
    assert repo.description == "Find uploaded words here."
    repo.description = ""
    await workflows.describe_workflows(setup)
    assert repo.description == "Find uploaded words here."


async def test_a_renamed_withdrawn_workflow_keeps_the_same_publication_pin(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    from dataclasses import replace

    bob = await signed_in(setup, acme.fake, 8)
    as_ = AsUser(8, acme.fake.mint(8))
    await acme.fake.workflows.create_workflow(as_, "bob", "tuned", CLASSIC)
    await workflows.create_version(setup, bob, "bob", "tuned", "v1")
    await _choose(setup, acme, sum_task, b"unicon/classic@v6", b"bob/tuned@v1", keep_as_draft=True)
    await publish(setup, acme, sum_task)
    await workflows.yank(setup, bob, "bob", "tuned", "v1", "Not for new tasks")
    repo = acme.fake.state.repos.pop(("bob", "tuned.workflow"))
    repo.owner = "robert"
    acme.fake.state.repos[("robert", "tuned.workflow")] = repo
    acme.fake.state.users[8] = replace(acme.fake.state.users[8], username="robert")
    result = await _choose(setup, acme, sum_task, b"bob/tuned@v1", b"robert/tuned@v1", confirm=True)
    assert isinstance(result, Published), result


async def test_org_search_merges_the_same_per_org_pages_as_the_adapter(
    setup: Setup, acme: Acme
) -> None:
    from unicon.services import orgs

    await orgs.create_by_operator(setup, "beta", description="Beta", admin_username="ada")
    ada = await signed_in(setup, acme.fake, 7)
    for number in range(30):
        await workflows.create(setup, ada, "acme", f"sample-{number}")
    await workflows.create(setup, ada, "beta", "sample-beta")
    pages = [
        await workflows.search(setup, ada, "sample", scope="orgs", page=page) for page in (1, 2, 3)
    ]
    assert [len(page.items) for page in pages] == [11, 10, 10]
    assert [page.next for page in pages] == [2, 3, None]
    assert len({(item.owner, item.name) for page in pages for item in page.items}) == 31


async def _described(setup: Setup, acme: Acme, readme: bytes) -> str | None:
    """The description bob's new workflow gets from `readme` at its first
    version, over a description it held before."""
    bob = await signed_in(setup, acme.fake, 8)
    as_ = AsUser(8, acme.fake.mint(8))
    await acme.fake.workflows.create_workflow(as_, "bob", "large", {**CLASSIC, "README.md": readme})
    repo = acme.fake.state.repo("bob", "large.workflow")
    repo.description = "Kept description"
    await workflows.create_version(setup, bob, "bob", "large", "v1")
    return repo.description


async def test_a_large_readme_gets_a_description_from_its_start(setup: Setup, acme: Acme) -> None:
    # A README of any length is described from its first 64 KiB.
    readme = b"# Large\n\nFrom the **start**.\n\n" + b"x" * (300 * 1024)
    assert await _described(setup, acme, readme) == "From the start."
    (read,) = acme.fake.calls_to("read_workflow_media_prefix")
    assert read.arguments["size"] == README_PREFIX


async def test_a_character_cut_at_the_readmes_prefix_is_left_out(setup: Setup, acme: Acme) -> None:
    heading = b"# " + b"h" * (README_PREFIX - 8) + b"\n\n"
    readme = heading + "Caf\u00e9 au lait".encode()
    assert readme[:README_PREFIX].endswith(b"Caf\xc3")
    assert await _described(setup, acme, readme) == "Caf"


async def test_an_empty_readme_gives_an_empty_description(setup: Setup, acme: Acme) -> None:
    assert await _described(setup, acme, b"") == ""


async def test_a_readme_read_back_as_its_pointer_is_no_readme(setup: Setup, acme: Acme) -> None:
    assert await _described(setup, acme, pointer_text("0" * 64, 300 * 1024)) == "Kept description"

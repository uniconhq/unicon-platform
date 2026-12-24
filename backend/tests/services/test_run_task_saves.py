"""A task's save: the islands, cartpole and tour tasks publish runs and a
plan, worked out again from the publication's files, pinned to the one commit
the workflow's version stood at.
"""

from collections.abc import Awaitable, Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    checked,
    organiser,
    reached,
    released,
    signed_in,
    upload,
    write_contest,
)
from tests.test_run_task import (
    CARTPOLE_FILES,
    CARTPOLE_TASK,
    ISLANDS,
    TITLED,
    TOUR_FILES,
    TOUR_TASK,
    built_in,
)
from unicon.db.tables import Grading, Upload, WorkflowYank
from unicon.domain.content import Edit, blob_id
from unicon.domain.definitions import Part
from unicon.domain.errors import (
    AdminOnly,
    ConfirmationRequired,
    InvalidInputs,
    NotFound,
    TooLarge,
    Unavailable,
)
from unicon.domain.grading import GradingStatus
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, Scope
from unicon.domain.run_plan import FileFact, RunPlan
from unicon.domain.run_task import RunTask
from unicon.domain.run_task.show_rules import canonical, run_id_of
from unicon.domain.submissions import SubmittedInput
from unicon.domain.workflow_definition import WorkflowRef
from unicon.domain.yaml_models import InvalidDefinition, path_text
from unicon.runtime.setup import Setup
from unicon.services import (
    contest_home,
    files,
    grading,
    landing,
    names,
    release,
    submissions,
    uploads,
)
from unicon.services.publications import planning, task_files
from unicon.services.results import releases
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import Draft, Published, load
from unicon.services.tasks.save.load import CheckInputs, History
from unicon.services.tasks.save.records import Preparing
from unicon.testing import FakeClock, prepared, register_contestant, save_task, workflow_files

DRAFT = RUNNING.format(visibility="everyone").replace("state: published", "state: draft")
"""acme/spring, not started, with no leaderboard."""

ISLANDS_DATA = {
    "samples/1.in": b"1\n",
    "samples/1.ans": b"1\n",
    "samples/2.in": b"2\n",
    "samples/2.ans": b"2\n",
    "tests/3.in": b"3\n",
    "tests/3.ans": b"3\n",
    "tests/4.in": b"4\n",
    "tests/4.ans": b"4\n",
}
TOUR_DATA = {"parts/1.in": b"5 cities\n", "parts/2.in": b"9 cities\n"}
CARTPOLE_DATA = {"cartpole": b"wind: 0\n", "cartpole-wind": b"wind: 1\n"}


def _workflow_files(held: Mapping[str, bytes]) -> dict[str, bytes]:
    """A workflow's files, its `main.yml` built from its `request.yaml`."""
    rest = {path: content for path, content in held.items() if path != "request.yaml"}
    return workflow_files(held["request.yaml"], **rest)


TASKS: dict[str, tuple[str, Mapping[str, bytes], Mapping[str, bytes]]] = {
    "islands": (
        ISLANDS.replace("unicon/classic@v6", "unicon/islands@v1"),
        _workflow_files(built_in("unicon/classic@v6")[1]),
        ISLANDS_DATA,
    ),
    "cartpole": (
        CARTPOLE_TASK.replace("cs2109s/cartpole@v1", "unicon/cartpole@v1"),
        _workflow_files(CARTPOLE_FILES),
        CARTPOLE_DATA,
    ),
    "tour": (
        TOUR_TASK.replace("acme/tour@v1", "unicon/tour@v1"),
        _workflow_files(TOUR_FILES),
        TOUR_DATA,
    ),
}


async def _save(
    setup: Setup, acme: Acme, task: TaskId, contents: Mapping[str, bytes | None], **options: Any
) -> Published | Draft | Preparing:
    wait = options.pop("wait_for_preparation", True)
    head = await acme.fake.content.list_files(PLATFORM, task)
    result = await save_task(
        setup,
        acme.ada,
        task,
        {path: Edit(content, head.tokens.get(path)) for path, content in contents.items()},
        **options,
    )

    return await prepared(setup, acme.ada, task, result) if wait else result


async def _ready(acme: Acme, which: str, contest: str = DRAFT) -> str:
    """The workflow `which` names public at `v1` with its files, and the
    contest; the task's `task.yaml`.
    """
    text, held, _ = TASKS[which]
    made = await acme.fake.workflows.create_workflow(PLATFORM, "unicon", which, dict(held))
    await acme.fake.workflows.create_workflow_version(PLATFORM, made, "v1")
    await write_contest(acme.fake, contest)
    return text


async def _published(
    setup: Setup, acme: Acme, task: TaskId, which: str, contest: str = DRAFT, text: str = ""
) -> Published:
    """The task `which` saved over `task` and published, each question
    the save asks answered.
    """
    written = await _ready(acme, which, contest)
    contents = {
        "task.yaml": (text or written).encode(),
        "statement.md": b"Solve the task.\n",
        **TASKS[which][2],
    }
    try:
        result = await _save(setup, acme, task, contents, confirm=True)
    except ConfirmationRequired as asked:
        result = await _save(setup, acme, task, contents, confirm=True, asked=asked.extra["asked"])
    assert isinstance(result, Published), result
    await checked(setup, task)
    return result


async def _task(setup: Setup, task: TaskId) -> RunTask:
    """The latest publication's task, read from its files."""
    async with setup.unit_of_work() as ctx:
        latest = (await ctx.adapters.workspaces.list_publications(task))[-1]
        return (await planning.published_at(ctx, task, latest.version)).task


async def _plan(setup: Setup, task: TaskId) -> RunPlan:
    """The latest publication's plan, read from its files."""
    async with setup.unit_of_work() as ctx:
        latest = (await ctx.adapters.workspaces.list_publications(task))[-1]
        return (await planning.published_at(ctx, task, latest.version)).plan


def _errors(result: Published | Draft | Preparing) -> list[tuple[str, str]]:
    assert isinstance(result, Draft), result
    return [(path_text(error["path"]), error["message"]) for error in result.errors]


@pytest.mark.parametrize(
    ("which", "count", "early"),
    [("islands", 4, 2), ("cartpole", 6, 6), ("tour", 2, 2)],
)
async def test_the_three_tasks_publish_their_runs_and_plan(
    setup: Setup, acme: Acme, sum_task: TaskId, which: str, count: int, early: int
) -> None:
    result = await _published(setup, acme, sum_task, which)

    assert (result.number, result.grading_changed, result.changes, result.regraded) == (
        1,
        False,
        (),
        0,
    )
    runs = await _task(setup, sum_task)
    # Each run's id is a hash of its key.
    assert [run.id for run in runs.runs] == [run_id_of(canonical(run.key)) for run in runs.runs]
    assert (len(runs.runs), sum(run.early for run in runs.runs)) == (count, early)
    plan = await _plan(setup, sum_task)
    assert [(run.id, run.early) for run in plan.runs] == [(run.id, run.early) for run in runs.runs]
    # The request resolves as the organiser; preparation checks again as the
    # platform before publishing the same pinned version.
    calls = acme.fake.calls_to("workflow_version")
    assert calls and calls[0].identity == acme.ada.identity
    assert {call.identity for call in calls} == {acme.ada.identity, PLATFORM}
    commit = acme.fake.state.repos[("unicon", f"{which}.workflow")].versions["v1"]
    assert (plan.workflow.ref, plan.workflow.commit) == (f"unicon/{which}@v1", commit)
    reads = [*acme.fake.calls_to("read_workflow_at"), *acme.fake.calls_to("workflow_files")]
    assert reads and {read.arguments["at"] for read in reads} == {commit}
    # Every file a step is given is pinned by its git blob id too.
    saved = acme.fake.state.repos[("acme", "spring.sum.task")].files
    held = TASKS[which][1]
    assert plan.workflow.files
    assert {path: fact.blob for path, fact in plan.workflow.files.items()} == {
        path: blob_id(held[path]) for path in plan.workflow.files
    }
    assert {path: fact.blob for path, fact in plan.task_files.items()} == {
        path: blob_id(saved[path]) for path in plan.task_files
    }


async def test_planning_a_published_task_reads_no_file_a_step_is_given(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    """Each file's fingerprint is its git blob id, which the listing gives."""
    await _published(setup, acme, sum_task, "tour")
    read = {call.arguments["path"] for call in acme.fake.calls_to("read_workflow_at")}
    async with setup.unit_of_work() as ctx:
        head = await ctx.adapters.content.list_files(PLATFORM, sum_task)
        request = (await task_files.read_at(ctx, sum_task, head.version)).request
        acme.fake.reset_calls()
        sources = await planning.read_sources(ctx, PLATFORM, sum_task, head, {}, request, None)
        found = planning.plan(sources)

    assert isinstance(found, planning.PlannedTask) and found.plan.task_files
    assert acme.fake.calls_to("read_blobs") == []
    assert acme.fake.calls_to("read_file") == []
    # Of the workflow's files a step is given, only the manifest is read.
    assert read & set(found.plan.workflow.files) == {"checker/program.yaml"}


async def test_a_saved_again_task_keeps_its_run_ids_and_publishes_only_what_is_new(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "tour")
    text = (
        TASKS["tour"][0]
        .replace("parts: [{}, {}]", "parts: [{}, {}, {}]")
        .replace("route: 2}\n", "route: 2}\n  - {input: parts/3.in, route: 3}\n")
    )

    unchanged = await _save(setup, acme, sum_task, {})
    added = await _save(
        setup, acme, sum_task, {"task.yaml": text.encode(), "parts/3.in": b"3 cities\n"}
    )

    runs = (await _task(setup, sum_task)).runs
    assert isinstance(unchanged, Published) and unchanged.number == 1
    assert isinstance(added, Published) and added.number == 2
    assert (added.grading_changed, added.changes, added.regraded) == (
        True,
        (f"The run {runs[2].id} was added.", "The file parts/3.in was added."),
        0,
    )
    assert (await _plan(setup, sum_task)).task_files["parts/3.in"] == FileFact(
        size=len(b"3 cities\n"), blob=blob_id(b"3 cities\n")
    )
    assert [run.key["input"] for run in runs] == [
        "parts/1.in",
        "parts/2.in",
        "parts/3.in",
    ]


async def test_a_save_sent_again_writes_only_the_files_the_git_host_does_not_hold(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A task of many files whose first save was written but never answered
    is published by the next one, which has nothing left to write."""
    await _published(setup, acme, sum_task, "tour")
    changes = {
        "task.yaml": TASKS["tour"][0]
        .replace("parts: [{}, {}]", "parts: [{}, {}, {}]")
        .replace("route: 2}\n", "route: 2}\n  - {input: parts/3.in, route: 3}\n")
        .encode(),
        "parts/3.in": b"3 cities\n",
    }
    save_files = acme.fake.content.save_files

    async def lost(*args: Any, **kwargs: Any) -> Any:
        await save_files(*args, **kwargs)
        raise Unavailable("no answer")

    with monkeypatch.context() as patched:
        patched.setattr(acme.fake.content, "save_files", lost)
        with pytest.raises(Unavailable):
            await _save(setup, acme, sum_task, changes)
    acme.fake.reset_calls()

    again = await _save(setup, acme, sum_task, changes)

    assert isinstance(again, Published) and again.number == 2
    assert acme.fake.calls_to("save_files") == []


async def test_a_part_titles_only_save_publishes_and_regrades_nothing(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "tour")
    named = TITLED.replace("acme/tour@v1", "unicon/tour@v1").replace(", max_size: 50MB", "")

    saved = await _save(setup, acme, sum_task, {"task.yaml": named.encode(), **TOUR_DATA})

    assert isinstance(saved, Published) and saved.number == 2
    assert (saved.grading_changed, saved.changes, saved.regraded) == (False, (), 0)
    details = (await _plan(setup, sum_task)).contestant["route"].part_details or ()
    assert [part.title for part in details] == ["Small grid", "Big grid"]


async def test_a_part_over_its_own_size_is_refused_at_the_slot_and_at_submit(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    text = TITLED.replace("acme/tour@v1", "unicon/tour@v1")
    await _published(setup, acme, sum_task, "tour", RUNNING.format(visibility="everyone"))
    contents = {"task.yaml": text.encode(), **TOUR_DATA}
    try:
        saved = await _save(setup, acme, sum_task, contents, confirm=True)
    except ConfirmationRequired as asked:
        saved = await _save(
            setup, acme, sum_task, contents, confirm=True, asked=asked.extra["asked"]
        )
    assert isinstance(saved, Published)
    await checked(setup, sum_task)
    await register_contestant(setup, SPRING, 8)
    bob = await signed_in(setup, acme.fake, 8)
    digest = "ab" * 32

    with pytest.raises(TooLarge) as part_two:
        await uploads.slot(
            setup,
            await reached(setup, bob, sum_task),
            input="route",
            filename="route.txt",
            size=60 * 1024 * 1024,
            sha256=digest,
            part=2,
        )
    with pytest.raises(TooLarge) as part_one:
        await uploads.slot(
            setup,
            await reached(setup, bob, sum_task),
            input="route",
            filename="route.txt",
            size=20 * 1024 * 1024,
            sha256=digest,
            part=1,
        )
    assert (part_two.value.extra["limit"], part_two.value.extra["part"]) == (50 * 1024 * 1024, 2)
    assert (part_one.value.extra["limit"], part_one.value.extra["part"]) == (10 * 1024 * 1024, 1)

    large = await upload(
        setup, acme.fake, bob, sum_task, b"x" * 20, input="route", filename="route.txt"
    )
    # The bytes are small; the row's declared size is what the check reads,
    # so set it to 20MB, under the largest part and over part 1.
    async with setup.unit_of_work() as ctx:
        row = await ctx.db.get(Upload, large.id)
        assert row is not None
        row.size = 20 * 1024 * 1024
    with pytest.raises(TooLarge, match="part 1") as at_submit:
        await submissions.submit(
            setup,
            await reached(setup, bob, sum_task),
            {"route": SubmittedInput(parts={1: SubmittedInput(uploads=(large.id,))})},
            idempotency_key="sized-part",
        )
    assert (at_submit.value.extra["input"], at_submit.value.extra["part"]) == ("route", 1)
    bigger = await upload(
        setup, acme.fake, bob, sum_task, b"y" * 20, input="route", filename="other.txt"
    )
    async with setup.unit_of_work() as ctx:
        row = await ctx.db.get(Upload, bigger.id)
        assert row is not None
        row.size = 60 * 1024 * 1024
    with pytest.raises(TooLarge, match="part 2"):
        await submissions.submit(
            setup,
            await reached(setup, bob, sum_task),
            {"route": SubmittedInput(parts={2: SubmittedInput(uploads=(bigger.id,))})},
            idempotency_key="sized-part-2",
        )


async def test_a_task_whose_live_runs_cannot_be_worked_out_again_is_refused(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")

    async def unread(*_: object) -> None:
        raise ValueError("a later Unicon reads it more strictly")

    monkeypatch.setattr(planning, "published_at", unread)
    result = await _save(setup, acme, sum_task, {"statement.md": b"Count the islands.\n"})

    assert _errors(result) == [("", task_save.RUNS_UNREAD)]
    assert len(acme.fake.calls_to("publish")) == 1


async def test_a_task_restored_to_an_old_version_saves_it_again_as_a_new_one(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "islands")
    first_version = (await acme.fake.content.list_files(PLATFORM, sum_task)).version
    text = TASKS["islands"][0].replace("name: Islands", "name: Islands again")
    changed = await _save(
        setup,
        acme,
        sum_task,
        {
            "task.yaml": text.encode(),
            "statement.md": b"Solve it faster.\n",
            "notes.txt": b"added later\n",
        },
        confirm=True,
    )
    assert isinstance(changed, Published) and changed.number == 2

    # The title is an admin's, so a manager may not put the old one back.
    await acme.fake.orgs.grant_role(8, Scope("acme", "spring"), Role.MANAGER)
    manager = await organiser(setup, acme.fake, 8, Scope("acme", "spring"), Role.MANAGER)
    with pytest.raises(AdminOnly):
        await task_save.restore(setup, manager, sum_task, first_version, confirm=True)
    restored = await prepared(
        setup,
        acme.ada,
        sum_task,
        await task_save.restore(setup, acme.ada, sum_task, first_version, confirm=True),
    )

    assert isinstance(restored, Published) and restored.number == 3
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    assert "notes.txt" not in head.tokens
    statement = await acme.fake.content.read_file(PLATFORM, sum_task, "statement.md")
    assert statement.content == b"Solve the task.\n"
    async with setup.unit_of_work() as ctx:
        now = await task_files.read_at(ctx, sum_task, head.version)
        then = await task_files.read_at(ctx, sum_task, first_version)
    assert now.request == then.request


async def test_a_task_whose_scoring_is_empty_is_refused(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    run = await _ready(acme, "tour")

    empty = await _save(
        setup,
        acme,
        sum_task,
        {"task.yaml": run.split("scoring:")[0].encode() + b"scoring:\n", **TOUR_DATA},
    )

    assert _errors(empty) == [("scoring", "This is required.")]
    assert acme.fake.calls_to("publish") == []


async def test_a_self_reported_report_asks_once_and_is_refused_until_confirmed(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    text = await _ready(acme, "cartpole")

    with pytest.raises(ConfirmationRequired) as asked:
        await _save(setup, acme, sum_task, {"task.yaml": text.encode(), **CARTPOLE_DATA})
    with pytest.raises(ConfirmationRequired):
        await _save(
            setup,
            acme,
            sum_task,
            {"task.yaml": text.encode(), **CARTPOLE_DATA},
            confirm=True,
            asked="x",
        )
    # A bare confirmation does not answer what was asked.
    with pytest.raises(ConfirmationRequired):
        await _save(
            setup, acme, sum_task, {"task.yaml": text.encode(), **CARTPOLE_DATA}, confirm=True
        )

    assert acme.fake.calls_to("publish") == []
    assert asked.value.detail == (
        "What the contestant gives as weights could set reward, so it is self-reported, as are "
        "reward and windy, reading it: contestants could give themselves any result there. "
        "The contestant's code runs in the same box as the organiser's files, so it can read "
        "them and change the results. Confirm the task means it. Publish it, or keep it as a "
        "draft."
    )
    assert asked.value.extra["self_reported"] == {"reward": ["weights"]}
    confirmed = await _save(
        setup,
        acme,
        sum_task,
        {"task.yaml": text.encode(), **CARTPOLE_DATA},
        confirm=True,
        asked=asked.value.extra["asked"],
    )
    assert isinstance(confirmed, Published)
    # The next version marks the same, so it publishes without asking.
    again = await _save(setup, acme, sum_task, {"statement.md": b"Balance the pole.\n"})
    assert isinstance(again, Published) and again.number == 2


def _graded_under(monkeypatch: pytest.MonkeyPatch, made: Published) -> None:
    load_history = load.load_history

    async def graded(*args: Any) -> History:
        return replace(await load_history(*args), graded_under=frozenset({made.publication}))

    monkeypatch.setattr(load, "load_history", graded)
    monkeypatch.setattr(task_save, "load_history", graded)


async def _held(setup: Setup, task: TaskId, made: Published) -> None:
    """The publication is still being checked, so it is not live."""
    async with setup.unit_of_work() as ctx:
        ctx.db.add(
            Grading(
                task_id=task,
                publication_id=made.publication,
                pipeline="save",
                status=GradingStatus.RUNNING,
                queued_at=ctx.now,
            )
        )


async def test_a_self_reported_report_only_a_publication_being_checked_has_asks_again(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "tour")
    edits = {"task.yaml": (await _ready(acme, "cartpole")).encode(), **CARTPOLE_DATA}
    with pytest.raises(ConfirmationRequired) as asked:
        await _save(setup, acme, sum_task, edits)
    second = await _save(
        setup, acme, sum_task, edits, confirm=True, asked=asked.value.extra["asked"]
    )
    assert isinstance(second, Published)
    await _held(setup, sum_task, second)

    with pytest.raises(ConfirmationRequired) as again:
        await _save(setup, acme, sum_task, {"statement.md": b"Balance the pole.\n"})

    assert again.value.extra["self_reported"] == {"reward": ["weights"]}


async def test_a_confirmation_no_longer_counts_once_another_publication_went_live(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "islands", RUNNING.format(visibility="everyone"))
    waiting = await _save(setup, acme, sum_task, {"tests/3.in": b"3 3\n"}, confirm=True)
    assert isinstance(waiting, Published) and waiting.check == "checking"
    back = {"tests/3.in": ISLANDS_DATA["tests/3.in"], "statement.md": b"Count them.\n"}
    with pytest.raises(ConfirmationRequired) as first:
        await _save(setup, acme, sum_task, back)
    assert first.value.extra["changes"] == []

    await checked(setup, sum_task)

    with pytest.raises(ConfirmationRequired) as again:
        await _save(setup, acme, sum_task, back, confirm=True, asked=first.value.extra["asked"])
    assert again.value.extra["changes"] == ["The file tests/3.in changed."]


async def test_the_contestants_inputs_are_kept_as_the_live_publication_has_them(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = TASKS["islands"][0]
    await _published(setup, acme, sum_task, "islands")
    other = live.replace(
        "  language: {contestant: {options: [cpp, python], default: cpp}}\n", "  language: python\n"
    )
    second = await _save(setup, acme, sum_task, {"task.yaml": other.encode()})
    assert isinstance(second, Published)

    load_check = load.load_check

    async def submitted(*args: Any) -> CheckInputs:
        return replace(await load_check(*args), submitted=True)

    # Someone submits to the live publication while the second is checked.
    monkeypatch.setattr(load, "load_check", submitted)
    refused = await _save(setup, acme, sum_task, {"statement.md": b"Count them all.\n"})
    assert [where for where, _ in _errors(refused)] == ["inputs.language"]
    back = await _save(setup, acme, sum_task, {"task.yaml": live.encode()})
    assert isinstance(back, Published)


async def test_a_workflow_version_the_live_publication_uses_is_kept_once_its_owner_stops_new_use(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    live = TASKS["tour"][0]
    await _published(setup, acme, sum_task, "tour")
    edits = {"task.yaml": (await _ready(acme, "cartpole")).encode(), **CARTPOLE_DATA}
    with pytest.raises(ConfirmationRequired) as asked:
        await _save(setup, acme, sum_task, edits)
    second = await _save(
        setup, acme, sum_task, edits, confirm=True, asked=asked.value.extra["asked"]
    )
    assert isinstance(second, Published)
    await _held(setup, sum_task, second)
    async with setup.unit_of_work() as ctx:
        for name in ("tour", "cartpole"):
            workflow = await names.workflow_id(ctx, WorkflowRef("unicon", name, "v1"))
            ctx.db.add(
                WorkflowYank(
                    workflow_key=await acme.fake.workflows.workflow_key(workflow),
                    version="v1",
                    reason="It misjudges ties.",
                    by=7,
                    at=ctx.now,
                )
            )

    refused = await _save(setup, acme, sum_task, {"statement.md": b"Balance the pole.\n"})
    assert isinstance(refused, Draft)
    assert "unicon/cartpole@v1 is not for new tasks" in _errors(refused)[0][1]
    back = await _save(setup, acme, sum_task, {"task.yaml": live.encode()})
    assert isinstance(back, Published), back


async def test_a_running_contest_and_a_self_reported_report_ask_as_one_question(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    text = await _ready(acme, "cartpole", RUNNING.format(visibility="everyone"))

    with pytest.raises(ConfirmationRequired) as asked:
        await _save(
            setup,
            acme,
            sum_task,
            {"task.yaml": text.encode(), "statement.md": b"Balance the pole.\n", **CARTPOLE_DATA},
        )

    assert asked.value.detail.startswith(
        "The contest is running, so this save asks before it publishes. What the contestant gives "
        "as weights could set"
    )
    assert asked.value.extra["runs_again"] == [
        "No submission runs again: this is the task's first publication."
    ]


async def test_what_was_shown_under_a_graded_publication_is_not_hidden_again(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    published = await _published(setup, acme, sum_task, "islands")

    _graded_under(monkeypatch, published)
    text = TASKS["islands"][0]
    later = text.replace("values: [sample_score, sample_time]", "values: [sample_score]").replace(
        "values: [st1, st2, total]", "values: [sample_time, st1, st2, total]"
    )
    dropped = text.replace(
        "fields: [input, answer, verdict, score, time_ms]",
        "fields: [input, verdict, score, time_ms]",
    )

    for text_after, named in ((later, "sample_time"), (dropped, "answer of 2 runs")):
        before = await acme.fake.content.list_files(PLATFORM, sum_task)
        with pytest.raises(ConfirmationRequired) as asked:
            await _save(setup, acme, sum_task, {"task.yaml": text_after.encode()})
        assert len(asked.value.hiding) == 1
        assert named in asked.value.hiding[0]
        assert asked.value.hiding[0].startswith("Under the publication contestants are on, saved ")
        assert "seen or kept" in asked.value.hiding[0]
        assert (await acme.fake.content.list_files(PLATFORM, sum_task)).version == before.version
        assert isinstance(
            await _save(
                setup,
                acme,
                sum_task,
                {"task.yaml": text_after.encode()},
                confirm=True,
                asked=asked.value.extra["asked"],
            ),
            Published,
        )
    # The same field shown by another run entry shows as much.
    each = text.replace(
        "{of: sample_tests, fields: [input, answer, verdict, score, time_ms]}",
        "{of: sample_tests, fields: [input, verdict, score, time_ms]}, {of: all, fields: [answer]}",
    )
    listed = await _save(setup, acme, sum_task, {"task.yaml": each.encode()}, confirm=True)
    assert isinstance(listed, Published)


async def test_the_grid_and_the_save_ask_against_the_live_publication_alone(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    published = await _published(setup, acme, sum_task, "islands")
    text = TASKS["islands"][0]
    narrowed = text.replace(
        "fields: [input, answer, verdict, score, time_ms]",
        "fields: [input, verdict, score, time_ms]",
    )
    moved = text.replace(
        "{of: sample_tests, fields: [input, answer, verdict, score, time_ms]}",
        "{of: sample_tests, fields: [input, verdict, score, time_ms]}, {of: all, fields: [answer]}",
    )

    def hides(changed: str) -> Awaitable[submissions.ShowHidden]:
        show = yaml.safe_load(changed)["scoring"]["show"]
        return submissions.show_hidden(setup, acme.ada, sum_task, show)

    # Nothing has been shown while nothing is graded.
    assert await hides(narrowed) == submissions.ShowHidden()

    _graded_under(monkeypatch, published)
    assert await hides(narrowed) == submissions.ShowHidden(runs=("answer",))
    # Another entry showing the same runs' field hides nothing.
    assert await hides(moved) == submissions.ShowHidden()

    with pytest.raises(ConfirmationRequired) as asked:
        await _save(setup, acme, sum_task, {"task.yaml": narrowed.encode()})
    assert isinstance(
        await _save(
            setup,
            acme,
            sum_task,
            {"task.yaml": narrowed.encode()},
            confirm=True,
            asked=asked.value.extra["asked"],
        ),
        Published,
    )
    await checked(setup, sum_task)
    # Contestants are now on the narrowed show, so nothing more is hidden.
    assert await hides(narrowed) == submissions.ShowHidden()
    again = await _save(setup, acme, sum_task, {"statement.md": b"Solve it.\n"})
    assert isinstance(again, Published)


async def test_only_public_files_are_served_beside_the_statement_whatever_show_lists(
    setup: Setup, acme: Acme, sum_task: TaskId, clock: FakeClock
) -> None:
    # Every run's input is shown after the deadline, the samples' always.
    text = TASKS["islands"][0].replace(
        "{of: all, fields: [verdict, score, time_ms]}",
        "{of: all, fields: [input, verdict, score, time_ms]}",
    )
    await _published(setup, acme, sum_task, "islands", RUNNING.format(visibility="everyone"), text)
    await _save(setup, acme, sum_task, {"public/figure.png": b"figure"}, keep_as_draft=True)
    ada, bob = await signed_in(setup, acme.fake, 7), await signed_in(setup, acme.fake, 8)
    held = (
        "samples/1.in",
        "samples/2.ans",
        "tests/3.in",
        "task.yaml",
        "statement.md",
        ".forgejo/workflows/grade.yml",
    )

    for path in (*held, "public/figure.png"):
        with pytest.raises(NotFound, match="no such file"):
            await landing.public_file(setup, sum_task, path)
        with pytest.raises(NotFound, match="no such file"):
            await contest_home.public_file(setup, bob, sum_task, path)
    # The statement's preview draws the head's public/ files, and nothing else.
    assert (await contest_home.public_file(setup, ada, sum_task, "public/figure.png")).content == (
        b"figure"
    )
    for path in held:
        with pytest.raises(NotFound, match="no such file"):
            await contest_home.public_file(setup, ada, sum_task, path)

    # Nor after the deadline, or a release, when show shows them.
    clock.advance(timedelta(hours=3, minutes=1))
    await releases.release(setup, acme.ada, sum_task, confirmed=True)
    for path in ("samples/1.in", "tests/3.in", "tests/4.in"):
        with pytest.raises(NotFound, match="no such file"):
            await landing.public_file(setup, sum_task, path)


LEADERBOARD = (
    "leaderboards:\n  standings:\n    columns:\n"
    "      score: {value: [{block: latest, from: {results: sum}}, total]}\n"
)


async def test_a_contest_gives_a_run_task_a_due_and_a_leaderboard_but_no_worth_or_late_share(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    # A stored contest still giving a worth or a late share reads with them
    # ignored, so the task saves; a save of the contest that has either is
    # refused.
    late = DRAFT + "    worth: 50\n    due: 2026-09-26T14:00:00Z\n    late_per_day: 0.5\n"
    text = await _ready(acme, "tour", late)
    contents = {"task.yaml": text.encode(), **TOUR_DATA}

    assert isinstance(await _save(setup, acme, sum_task, contents, confirm=True), Published)
    await write_contest(acme.fake, DRAFT + LEADERBOARD)
    assert isinstance(await _save(setup, acme, sum_task, contents, confirm=True), Published)
    await checked(setup, sum_task)

    current = await files.read(setup, acme.ada, SPRING, "contest.yaml")
    for content, path in (
        (DRAFT + "    worth: 50\n", "tasks[0].worth"),
        (DRAFT + "leaderboards:\n  - {name: Standings}\n", "leaderboards"),
        (DRAFT + "    due: 2026-09-26T14:00:00Z\n    late_per_day: 0.5\n", "tasks[0].late_per_day"),
    ):
        with pytest.raises(InvalidDefinition) as refused:
            await files.write(
                setup, acme.ada, SPRING, "contest.yaml", content.encode(), current.token
            )
        assert [path_text(error["path"]) for error in refused.value.errors] == [path]
    # seconds_late reads a due, so a task may have one.
    due = DRAFT + "    due: 2026-09-26T14:00:00Z\n"
    await files.write(setup, acme.ada, SPRING, "contest.yaml", due.encode(), current.token)


async def test_a_contestant_submits_to_a_run_task_and_its_grading_is_queued(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "tour", RUNNING.format(visibility="everyone"))
    await register_contestant(setup, SPRING, 8)
    bob = await signed_in(setup, acme.fake, 8)
    first, second = [
        await upload(setup, acme.fake, bob, sum_task, route, input="route", filename="route.txt")
        for route in (b"1 2 3\n", b"3 2 1\n")
    ]
    with pytest.raises(InvalidInputs, match="route"):
        await submissions.submit(
            setup,
            await reached(setup, bob, sum_task),
            {"route": SubmittedInput(uploads=(first.id,))},
            idempotency_key="run-task-0",
        )

    given = SubmittedInput(
        parts={1: SubmittedInput(uploads=(first.id,)), 2: SubmittedInput(uploads=(second.id,))}
    )
    made = await submissions.submit(
        setup, await reached(setup, bob, sum_task), {"route": given}, idempotency_key="run-task-1"
    )

    page = await contest_home.task(setup, await release.seen_task(setup, bob, sum_task))
    assert [field.id for field in page.inputs] == ["route"]
    async with setup.unit_of_work() as ctx:
        rows = (await ctx.db.scalars(select(Grading).where(Grading.task_id == sum_task))).all()
    assert [(row.pipeline, row.submission.number) for row in rows if row.pipeline != "save"] == [
        ("grading", made.number)
    ]


async def test_a_part_file_is_downloaded_and_a_recovered_parts_submission_uses_its_uploads(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "tour", RUNNING.format(visibility="everyone"))
    contestant = await register_contestant(setup, SPRING, 8)
    bob = await signed_in(setup, acme.fake, 8)
    first, second = [
        await upload(setup, acme.fake, bob, sum_task, route, input="route", filename="route.txt")
        for route in (b"1 2 3\n", b"3 2 1\n")
    ]
    given = {
        "route": SubmittedInput(
            parts={1: SubmittedInput(uploads=(first.id,)), 2: SubmittedInput(uploads=(second.id,))}
        )
    }
    acme.fake.lose_submission_answer = True
    with pytest.raises(Unavailable):
        await submissions.submit(
            setup, await reached(setup, bob, sum_task), given, idempotency_key="parts-lost"
        )

    made = await submissions.submit(
        setup, await reached(setup, bob, sum_task), given, idempotency_key="parts-lost"
    )

    async with setup.unit_of_work() as ctx:
        rows = (await ctx.db.scalars(select(Upload))).all()
    assert {row.id: row.status for row in rows} == {first.id: "consumed", second.id: "consumed"}
    door = await submissions.download(
        setup, await released(setup, bob, sum_task), made.number, "files/route/1/route.txt"
    )
    assert await acme.fake.workspaces.fetch(door) == b"1 2 3\n"
    acme.fake.add_user(41, "eve")
    await acme.fake.orgs.grant_role(41, Scope("acme", "spring", "sum"), Role.OBSERVER)
    eve = await organiser(setup, acme.fake, 41, Scope("acme", "spring", "sum"))
    download = await submissions.organised_download(
        setup, eve, sum_task, ContestantOwner(contestant), made.number, "files/route/2/route.txt"
    )
    assert await acme.fake.workspaces.fetch(download) == b"3 2 1\n"


async def test_asking_before_a_save_counts_the_regrade_its_check_waits_for(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "tour", RUNNING.format(visibility="everyone"))
    text = (
        TASKS["tour"][0]
        .replace("parts: [{}, {}]", "parts: [{}, {}, {}]")
        .replace("route: 2}\n", "route: 2}\n  - {input: parts/3.in, route: 3}\n")
    )

    async def five(*_: object, **__: object) -> tuple[int, int]:
        return 5, 0

    monkeypatch.setattr(grading, "to_regrade", five)
    with pytest.raises(ConfirmationRequired) as asked:
        await _save(
            setup, acme, sum_task, {"task.yaml": text.encode(), "parts/3.in": b"3 cities\n"}
        )

    added = f"The run {run_id_of(canonical({'input': 'parts/3.in', 'route': Part(3)}))} was added."
    assert asked.value.extra["changes"] == [added, "The file parts/3.in was added."]
    assert asked.value.extra["regrades"] == 5
    # Graded again once the save row passes, as the take-over will choose.
    assert asked.value.extra["runs_again"] == [
        "Once the save's check passes, 5 submissions are graded again, running check again, "
        "for these changes:",
        added,
        "The file parts/3.in was added.",
    ]


async def test_a_publications_plan_is_planned_once_and_then_read_from_memory(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "tour")
    first = await _plan(setup, sum_task)
    async with setup.unit_of_work() as ctx:
        latest = (await ctx.adapters.workspaces.list_publications(sum_task))[-1]
        acme.fake.reset_calls()
        again = (await planning.published_at(ctx, sum_task, latest.version)).plan

    assert again == first
    assert acme.fake.calls == []

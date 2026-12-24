"""A saved task stays on its publication until its packages are ready."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from unittest.mock import Mock

import psycopg
import pytest
from pydantic import ValidationError
from sqlalchemy import event, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.services.conftest import RUNNING, Acme, check_passes, make_task
from tests.services.test_run_task_saves import (
    TASKS,
    _graded_under,
    _published,
    _ready,
    _save,
    _workflow_files,
)
from tests.test_run_task import built_in
from unicon.adapters.git_host.fake.state import token_of
from unicon.db.tables import EnvironmentPreparation, Grading, WorkflowYank
from unicon.domain import exact_json
from unicon.domain.ci_files.task_file import GRADE_PATH, SAVE_PATH
from unicon.domain.content import Edit
from unicon.domain.environment import (
    LOCK_FILE,
    PLATFORMS,
    TASK_SET,
    Asked,
    Environment,
    EnvironmentLock,
    own_set,
)
from unicon.domain.errors import ConfirmationRequired, Rejected, TooLarge, Unavailable
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import PublicationId, TaskId, VersionId
from unicon.domain.keys import key_from_name
from unicon.domain.workflow_definition import WorkflowRef
from unicon.domain.yaml_models import Problem, load_yaml, problems_of
from unicon.port.packages import Missing, PreparedEnvironment
from unicon.port.uploads import PackagePlace, UploadPlace
from unicon.runtime import setup as runtime_setup
from unicon.runtime.memo import Memo
from unicon.runtime.setup import Setup
from unicon.services import names
from unicon.services.publications import task_files
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import prepare
from unicon.services.tasks.save.prepare import Preparation, Prepared
from unicon.services.tasks.save.records import Draft, Preparing, Published
from unicon.testing import CALLBACK_PATH, FakeClock, head_request, prepared


@pytest.mark.parametrize(
    "entry",
    [
        "numpy @ https://localhost/file.whl",
        "-r requirements.txt",
        "--index-url https://localhost",
        "./numpy",
        "numpy; python_version>'3'",
        "https://localhost/file.whl",
    ],
)
def test_only_public_package_names_and_versions_are_accepted(entry: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Environment.model_validate({"python": {"packages": [entry]}})
    assert [problem["message"] for problem in problems_of(caught.value)] == [
        f"{entry} is not a package and version. Name a package from PyPI, such as numpy==2.3.*"
    ]


def test_names_extras_and_pep508_specifiers_are_kept() -> None:
    value = Environment.model_validate(
        {"python": {"packages": ["numpy==2.3.*", "requests[socks]>=2,<3"]}}
    )
    assert value.requirements()["python"]["packages"] == [
        "numpy==2.3.*",
        "requests[socks]<3,>=2",
    ]


async def _lock(setup: Setup, task: TaskId, at: VersionId) -> EnvironmentLock | None:
    """The lock inside the task's `grade.yml` at `at`."""
    async with setup.unit_of_work() as ctx:
        return (await task_files.read_at(ctx, task, at)).lock


async def _preparation(setup: Setup, acme: Acme, task: TaskId) -> Preparation:
    found = await prepare.read(setup, acme.ada, task)
    assert found is not None
    return found


def _held_up(acme: Acme, monkeypatch: pytest.MonkeyPatch) -> tuple[asyncio.Event, asyncio.Event]:
    """Every preparation from now on sets the first event and waits for the second."""
    entered, release = asyncio.Event(), asyncio.Event()
    resolver = acme.fake.packages.prepare

    @asynccontextmanager
    async def delayed(*args: Any, **kwargs: Any) -> AsyncIterator[PreparedEnvironment]:
        entered.set()
        await release.wait()
        async with resolver(*args, **kwargs) as result:
            yield result

    monkeypatch.setattr(acme.fake.packages, "prepare", delayed)
    return entered, release


async def _change(setup: Setup, acme: Acme, task: TaskId, package: str = "numpy") -> Preparing:
    request = await head_request(setup, task)
    result = await _save(
        setup,
        acme,
        task,
        {"task.yaml": request + f"environment:\n  python:\n    packages: [{package}]\n".encode()},
        confirm=True,
        wait_for_preparation=False,
    )
    assert isinstance(result, Preparing)
    return result


async def test_save_answers_before_resolution_then_publishes_its_dual_platform_lock_and_reuses_it(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = await _published(setup, acme, sum_task, "islands")
    calls_before = len(acme.fake.packages.calls)
    entered, release = _held_up(acme, monkeypatch)
    made = await _change(setup, acme, sum_task)
    await entered.wait()
    assert (await _preparation(setup, acme, sum_task)).status == "preparing"
    assert (await acme.fake.workspaces.list_publications(sum_task))[-1].id == previous.publication
    release.set()
    await setup.settle()
    done = await _preparation(setup, acme, sum_task)
    assert done.id == made.preparation and done.status == "ready", done.reason
    publications = await acme.fake.workspaces.list_publications(sum_task)
    assert len(publications) == 2
    # The lock is written, and read by the build of the workflow's checker,
    # in the one change that is published.
    repo = acme.fake.state.repos[("acme", "spring.sum.task")]
    (prepared,) = [each for each in repo.history if each.version == publications[-1].version]
    assert prepared.message == "Prepare task plan"
    assert repo.touched[prepared.version] == {LOCK_FILE, SAVE_PATH}
    parsed = await _lock(setup, sum_task, publications[-1].version)
    assert parsed is not None
    assert set(parsed.sets[TASK_SET]) == set(PLATFORMS)
    assert all(
        language["python"].asked == {"packages": ["numpy"]}
        for language in parsed.sets[TASK_SET].values()
    )
    same = await _save(setup, acme, sum_task, {}, confirm=True)
    assert isinstance(same, Published)
    assert len(acme.fake.packages.calls) == calls_before + 1


def _unheld(acme: Acme, lock: EnvironmentLock) -> set[str]:
    held = {digest for digest, _ in acme.fake.uploads.held.get("unicon/packages", {})}
    return lock.pieces().keys() - held


async def _live_lock(setup: Setup, acme: Acme, task: TaskId) -> EnvironmentLock:
    publication = (await acme.fake.workspaces.list_publications(task))[-1]
    lock = await _lock(setup, task, publication.version)
    assert lock is not None and lock.pieces()
    return lock


async def test_a_lock_of_another_version_is_prepared_again_by_the_next_save(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _change(setup, acme, sum_task)
    await setup.settle()
    repo = acme.fake.state.repos[("acme", "spring.sum.task")]
    older = exact_json.loads(repo.files[LOCK_FILE]) | {"version": 4}
    for language in older["sets"][TASK_SET].values():
        language["python"]["sdists"] = []
    files = {LOCK_FILE: exact_json.dumps(older).encode()}
    repo.files |= files
    repo.tokens[LOCK_FILE] = token_of(files[LOCK_FILE])
    repo.snapshots = {version: held | files for version, held in repo.snapshots.items()}
    monkeypatch.setattr(setup, "_memo", Memo(setup.clock))
    before = len(acme.fake.packages.calls)

    await _save(setup, acme, sum_task, {}, confirm=True)
    await setup.settle()

    assert len(acme.fake.packages.calls) == before + 1
    lock = await _live_lock(setup, acme, sum_task)
    assert lock.sets[TASK_SET][PLATFORMS[0]]["python"].asked == {"packages": ["numpy"]}


async def test_a_second_task_with_the_same_languages_downloads_nothing(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _change(setup, acme, sum_task)
    await setup.settle()
    second = await make_task(setup, acme, "product")

    await _change(setup, acme, second)
    await setup.settle()

    first, again = acme.fake.packages.fetched
    lock = await _live_lock(setup, acme, second)
    assert first == lock.pieces().keys() and again == set()
    assert not _unheld(acme, lock)


async def test_the_packages_of_a_publication_outlive_the_hosts_cleanup(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _change(setup, acme, sum_task)
    await setup.settle()
    acme.fake.uploads.put(PackagePlace(), b"a piece of a preparation that was replaced")

    acme.fake.uploads.clean_packages()

    lock = await _live_lock(setup, acme, sum_task)
    assert not _unheld(acme, lock)
    assert acme.fake.uploads.held["unicon/packages"].keys() == lock.pieces().items()

    # A later save takes numpy from that lock, and names it with its own.
    request = await head_request(setup, sum_task)
    more = request.replace(b"environment:\n", b"environment:\n  ruby: {}\n")
    await _save(setup, acme, sum_task, {"task.yaml": more}, confirm=True)
    acme.fake.uploads.clean_packages()
    later = await _live_lock(setup, acme, sum_task)
    assert lock.pieces().keys() < later.pieces().keys()
    assert not _unheld(acme, later)


async def test_a_save_stores_again_the_packages_its_lock_names_and_the_host_removed(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _change(setup, acme, sum_task)
    await setup.settle()
    lock = await _live_lock(setup, acme, sum_task)
    acme.fake.uploads.named.clear()
    acme.fake.uploads.clean_packages()
    assert _unheld(acme, lock)

    saved = await _save(setup, acme, sum_task, {}, confirm=True)

    assert isinstance(saved, Published)
    assert not _unheld(acme, await _live_lock(setup, acme, sum_task))


async def test_a_draft_with_errors_keeps_the_lock_its_head_was_prepared_with(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "islands")
    await _change(setup, acme, sum_task)
    await setup.settle()
    repo = acme.fake.state.repos[("acme", "spring.sum.task")]
    locked = await _lock(setup, sum_task, repo.history[-1].version)
    assert locked is not None

    request = await head_request(setup, sum_task)
    broken = request.replace(b"inputs:\n", b"inputs:\n  nonsense: 1\n", 1)
    draft = await _save(setup, acme, sum_task, {"task.yaml": broken})

    assert isinstance(draft, Draft)
    assert await _lock(setup, sum_task, repo.history[-1].version) == locked


async def test_first_packages_warn_about_the_python_steps_before_preparing(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unicon.runtime.context import Context
    from unicon.services import grading

    await _published(
        setup, acme, sum_task, "islands", contest=RUNNING.format(visibility="everyone")
    )
    content = (
        await head_request(setup, sum_task) + b"environment:\n  python:\n    packages: [numpy]\n"
    )

    async def five(
        ctx: Context, task: TaskId, *, limit: int | None = None, scores: bool = False
    ) -> tuple[int, int]:
        return 5, 0

    monkeypatch.setattr(grading, "to_regrade", five)
    with pytest.raises(ConfirmationRequired) as asked:
        await _save(setup, acme, sum_task, {"task.yaml": content})
    assert asked.value.extra["regrades"] == 5
    assert "The inputs of the step solution changed." in asked.value.extra["changes"]
    assert any("solution" in line for line in asked.value.extra["runs_again"])
    result = await _save(
        setup,
        acme,
        sum_task,
        {"task.yaml": content},
        confirm=True,
        asked=asked.value.extra["asked"],
        wait_for_preparation=False,
    )
    assert isinstance(result, Preparing)
    await setup.settle()
    state = await _preparation(setup, acme, sum_task)
    assert state.status == "ready", state.reason
    assert state.result is not None
    changed = state.result["changes"]
    assert isinstance(changed, list)
    assert "The inputs of the step solution changed." in changed
    assert "The task's Python packages changed." not in changed


@pytest.mark.parametrize(
    "failure",
    [
        Rejected("There is no Python 3.14 wheel for old-package"),
        TooLarge("The packages total more than the limit"),
    ],
)
async def test_a_refused_preparation_keeps_the_previous_publication(
    setup: Setup,
    acme: Acme,
    sum_task: TaskId,
    failure: Rejected | TooLarge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous = await _published(setup, acme, sum_task, "islands")

    monkeypatch.setattr(acme.fake.packages, "prepare", Mock(side_effect=failure))
    await _change(setup, acme, sum_task)
    await setup.settle()
    state = await _preparation(setup, acme, sum_task)
    assert state.status == "refused" and state.reason == str(failure)
    assert (await acme.fake.workspaces.list_publications(sum_task))[-1].id == previous.publication


async def test_a_package_that_cannot_be_prepared_is_refused_at_its_place_in_the_task(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "islands")
    problem = Problem(path=("environment", "python", "packages", 0), message="Move docopt.")
    acme.fake.packages.refused = [problem]

    await _change(setup, acme, sum_task)
    await setup.settle()

    state = await _preparation(setup, acme, sum_task)
    assert (state.status, state.reason, state.errors) == ("refused", "Move docopt.", (problem,))


async def test_an_unexpected_failure_refuses_the_preparation_instead_of_leaving_it_preparing(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = await _published(setup, acme, sum_task, "islands")

    bug = KeyError("an unexpected bug")
    monkeypatch.setattr(acme.fake.packages, "prepare", Mock(side_effect=bug))
    await _change(setup, acme, sum_task)
    await setup.settle()
    state = await _preparation(setup, acme, sum_task)
    assert state.status == "refused" and state.reason == prepare.FAILED
    assert (await acme.fake.workspaces.list_publications(sum_task))[-1].id == previous.publication


async def test_a_later_save_replaces_work_before_it_can_write_or_publish(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    repo = acme.fake.state.repos[("acme", "spring.sum.task")]
    before = len(repo.history)
    entered, release = _held_up(acme, monkeypatch)
    held = dict(acme.fake.uploads.held.get("unicon/packages", {}))
    first = await _change(setup, acme, sum_task)
    await entered.wait()
    second = await _save(
        setup, acme, sum_task, {"statement.md": b"A later saved statement.\n"}, keep_as_draft=True
    )
    assert isinstance(second, Draft)
    assert second.version != first.version
    release.set()
    await setup.settle()
    assert await prepare.read(setup, acme.ada, sum_task) is None
    # It stopped at its first language, storing nothing more.
    assert acme.fake.uploads.held.get("unicon/packages", {}) == held
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    assert head.version == second.version
    assert "Prepare task plan" not in [each.message for each in repo.history[before:]]


async def test_a_save_publishes_over_one_that_went_live_while_its_packages_were_prepared(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    waiting = await _save(setup, acme, sum_task, {"tests/3.in": b"3 3\n"}, confirm=True)
    assert isinstance(waiting, Published) and waiting.check == "checking"
    entered, release = _held_up(acme, monkeypatch)
    await _change(setup, acme, sum_task)
    await entered.wait()

    await check_passes(setup, sum_task)
    release.set()
    await setup.settle()

    state = await _preparation(setup, acme, sum_task)
    assert state.status == "ready" and state.result is not None, state
    assert state.result["number"] == waiting.number + 1
    # Compared with the publication live by now, which has the new test already.
    assert waiting.changes == ("The file tests/3.in changed.",)
    assert state.result["changes"] == ["The inputs of the step solution changed."]


async def test_a_save_asks_again_when_it_hides_what_went_live_while_its_packages_were_prepared(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    shows = TASKS["islands"][0]
    hides = shows.replace(
        "fields: [input, answer, verdict, score, time_ms]", "fields: [input, verdict, score]"
    )
    first = await _published(setup, acme, sum_task, "islands", text=hides)
    _graded_under(monkeypatch, first)
    # Contestants are shown the answers once this one's check passes.
    waiting = await _save(setup, acme, sum_task, {"task.yaml": shows.encode()}, confirm=True)
    assert isinstance(waiting, Published) and waiting.check == "checking"
    entered, release = _held_up(acme, monkeypatch)
    packages = "environment:\n  python:\n    packages: [numpy]\n"
    edits = {"task.yaml": (hides + packages).encode()}
    saved = await _save(setup, acme, sum_task, edits, wait_for_preparation=False)
    assert isinstance(saved, Preparing)
    await entered.wait()

    await check_passes(setup, sum_task)
    release.set()
    await setup.settle()

    state = await _preparation(setup, acme, sum_task)
    assert (state.status, state.reason) == ("refused", prepare.ASKS_AGAIN)
    assert (await acme.fake.workspaces.list_publications(sum_task))[-1].id == waiting.publication
    with pytest.raises(ConfirmationRequired) as asked:
        await _save(setup, acme, sum_task, {})
    assert "answer of 2 runs" in asked.value.hiding[0]
    again = await _save(setup, acme, sum_task, {}, confirm=True, asked=asked.value.extra["asked"])
    assert isinstance(again, Published) and again.number == waiting.number + 1


async def test_a_task_refused_once_its_packages_are_prepared_is_left_as_it_was_saved(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = await _ready(acme, "islands")
    entered, release = _held_up(acme, monkeypatch)
    files = {"task.yaml": text.encode(), "statement.md": b"Count.\n", **TASKS["islands"][2]}
    made = await _save(setup, acme, sum_task, files, confirm=True, wait_for_preparation=False)
    assert isinstance(made, Preparing)
    await entered.wait()
    # Its owner stops new use of the workflow meanwhile.
    async with setup.unit_of_work() as ctx:
        workflow = await names.workflow_id(ctx, WorkflowRef("unicon", "islands", "v1"))
        key = await acme.fake.workflows.workflow_key(workflow)
        ctx.db.add(WorkflowYank(workflow_key=key, version="v1", reason="Ties.", by=7, at=ctx.now))

    release.set()
    await setup.settle()

    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    assert head.version == made.version
    state = await _preparation(setup, acme, sum_task)
    refused = (
        "unicon/islands@v1 is not for new tasks. Its owner stopped new use of this version: Ties."
    )
    assert state.status == "refused"
    assert state.reason == f"There is a problem with the task's settings: {refused}"
    assert state.errors == (Problem(path=("workflow",), message=refused),)


async def test_a_preparation_a_restart_cut_short_can_be_saved_again(
    setup: Setup, acme: Acme, sum_task: TaskId, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    resolver = acme.fake.packages.prepare
    entered, _ = _held_up(acme, monkeypatch)
    await _change(setup, acme, sum_task)
    await entered.wait()
    monkeypatch.setattr(runtime_setup, "STOP_GRACE_SECONDS", 0.1)
    await setup.stop()
    monkeypatch.setattr(acme.fake.packages, "prepare", resolver)

    restarted = Setup.build(
        setup.settings,
        callback_path=CALLBACK_PATH,
        adapters=acme.fake,
        clock=clock,
        keys=key_from_name,
    )
    try:
        await prepare.interrupt(restarted)
        assert (await _preparation(restarted, acme, sum_task)).reason == prepare.INTERRUPTED
        again = await _save(restarted, acme, sum_task, {})
    finally:
        await restarted.stop()

    assert isinstance(again, Published) and again.number == 2


@pytest.mark.parametrize("prepares", [False, True])
async def test_a_save_publishes_the_same_whether_or_not_its_packages_are_prepared_first(
    setup: Setup, acme: Acme, sum_task: TaskId, prepares: bool
) -> None:
    await _published(setup, acme, sum_task, "islands")
    await _change(setup, acme, sum_task)
    await setup.settle()
    await check_passes(setup, sum_task)
    if prepares:
        acme.fake.uploads.named.clear()
    text = (await head_request(setup, sum_task)).replace(b"time_limit: 2", b"time_limit: 3")
    edits = {"task.yaml": text, "statement.md": b"Count them.\n"}
    before = await acme.fake.content.list_files(PLATFORM, sum_task)

    saved = await _save(setup, acme, sum_task, edits, confirm=True, wait_for_preparation=False)
    assert isinstance(saved, Preparing) is prepares
    result = await prepared(setup, acme.ada, sum_task, saved)

    assert isinstance(result, Published)
    assert (result.number, result.grading_changed) == (3, True)
    assert result.changes == ("The inputs of the step solution changed.",)
    assert (result.check, result.effect.reading) == ("checking", ("The statement changes.",))
    after = await acme.fake.content.list_files(PLATFORM, sum_task)
    assert {path for path in after.tokens if after.tokens[path] != before.tokens.get(path)} == {
        "statement.md",
        GRADE_PATH,
    }
    assert after.tokens.keys() == before.tokens.keys()


async def test_a_republish_reads_each_thing_at_forgejo_once(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await _published(setup, acme, sum_task, "islands")
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    edit = Edit(b"Count the islands.\n", head.tokens["statement.md"])
    acme.fake.reset_calls()

    async with setup.unit_of_work() as ctx:
        saved = await task_save.save(ctx, acme.ada, sum_task, {"statement.md": edit})
        calls = [call.operation for call in acme.fake.calls]

    assert isinstance(saved, Published)
    assert sorted(calls) == [
        "list_files",
        "list_publications",
        "machines",
        "publish",
        "read_file",
        "save_files",
        "workflow_key",
        "workflow_version",
    ]


async def test_background_publication_holds_the_contest_and_task_against_other_writes(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unicon.services import locks

    await _published(setup, acme, sum_task, "islands")
    original = acme.fake.workspaces.publish
    observed: list[bool] = []

    async def guarded(task: TaskId, at: VersionId, note: str) -> PublicationId:
        async with setup.unit_of_work() as probe:
            for space, place in (
                (int(locks.Lock.RULES), "acme/spring"),
                (int(locks.Lock.TASK), str(task)),
            ):
                available = await probe.db.scalar(
                    text("SELECT pg_try_advisory_xact_lock(:space, hashtext(:place))"),
                    {"space": space, "place": place},
                )
                observed.append(bool(available))
        return await original(task, at, note)

    monkeypatch.setattr(acme.fake.workspaces, "publish", guarded)
    await _change(setup, acme, sum_task)
    await setup.settle()
    assert (await _preparation(setup, acme, sum_task)).status == "ready"
    assert observed == [False, False]


async def test_only_the_pieces_are_time_limited_and_not_the_publication_after_them(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    original = acme.fake.workspaces.publish

    async def slow(task: TaskId, at: VersionId, note: str) -> PublicationId:
        made = await original(task, at, note)
        await asyncio.sleep(2.2)
        return made

    monkeypatch.setattr(prepare, "LIMIT", timedelta(seconds=2))
    monkeypatch.setattr(acme.fake.workspaces, "publish", slow)
    await _change(setup, acme, sum_task)
    await setup.settle()
    state = await _preparation(setup, acme, sum_task)
    assert state.status == "ready", state.reason
    assert state.result is not None
    latest = (await acme.fake.workspaces.list_publications(sum_task))[-1]
    assert str(latest.id) == state.result["publication"]
    async with setup.unit_of_work() as ctx:
        rows = await ctx.db.scalars(
            select(Grading.id).where(
                Grading.task_id == sum_task,
                Grading.pipeline == "save",
                Grading.publication_id == latest.id,
            )
        )
        assert list(rows)


async def test_at_most_two_preparations_resolve_at_once(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unicon.runtime.context import Context

    monkeypatch.setattr(prepare, "ROOM", asyncio.Semaphore(prepare.AT_ONCE))
    inside, most = 0, 0
    two, release = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def counted(
        asked: Asked,
        *,
        cap: int,
        missing: Missing,
        previous: EnvironmentLock | None = None,
        proceed: Callable[[], Awaitable[None]] | None = None,
        cuda: int | None = None,
    ) -> AsyncIterator[PreparedEnvironment]:
        nonlocal inside, most
        inside += 1
        most = max(most, inside)
        if inside == 2:
            two.set()
        await release.wait()
        inside -= 1
        yield PreparedEnvironment(EnvironmentLock(sets={}), {})

    async def unused(ctx: Context, prepared: Prepared) -> Published:
        raise Rejected("nothing to publish")

    monkeypatch.setattr(acme.fake.packages, "prepare", counted)
    async with setup.unit_of_work() as ctx:
        for number in range(3):
            await prepare.start(
                ctx,
                acme.ada,
                TaskId(f"{sum_task}{number}"),
                VersionId("a" * 40),
                {TASK_SET: Environment()},
                unused,
                cuda=None,
            )
    await two.wait()
    await asyncio.sleep(0.05)
    assert (inside, most) == (2, 2)
    release.set()
    await setup.settle()
    assert most == 2


async def test_two_preparations_at_once_store_a_piece_they_share_once(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prepare, "ROOM", asyncio.Semaphore(prepare.AT_ONCE))
    monkeypatch.setattr(prepare, "STORING", asyncio.Lock())
    second = await make_task(setup, acme, "product")
    sent: list[str] = []
    keep = acme.fake.uploads.store

    async def slow(place: UploadPlace, *, digest: str, **sending: Any) -> None:
        # As Forgejo answers the later of two uploads of one object at once.
        if digest in sent:
            raise Unavailable("duplicate key value violates unique constraint")
        sent.append(digest)
        await asyncio.sleep(0.05)
        await keep(place, digest=digest, **sending)

    monkeypatch.setattr(acme.fake.uploads, "store", slow)
    entered, release = _held_up(acme, monkeypatch)
    for task in (sum_task, second):
        entered.clear()
        await _change(setup, acme, task)
        await entered.wait()
    release.set()
    await setup.settle()

    for task in (sum_task, second):
        state = await _preparation(setup, acme, task)
        assert state.status == "ready", state.reason
        assert (await _live_lock(setup, acme, task)).pieces().keys() == set(sent)
    # Both had downloaded them.
    assert acme.fake.packages.fetched == [set(sent), set(sent)]


async def test_a_preparation_left_by_a_restart_is_interrupted_at_start_up(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    async with setup.unit_of_work() as ctx:
        ctx.db.add(EnvironmentPreparation(task_id=str(sum_task), status="preparing"))
    await prepare.interrupt(setup)

    result = await _preparation(setup, acme, sum_task)
    assert result.status == "refused" and result.reason == prepare.INTERRUPTED


async def test_a_preparation_the_database_drops_out_of_is_refused_once_it_answers_again(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    left = 0

    def refuse(*_: object) -> None:
        nonlocal left
        if left:
            left -= 1
            raise psycopg.OperationalError("the database system is starting up")

    @asynccontextmanager
    async def dropped(*args: Any, **kwargs: Any) -> AsyncIterator[PreparedEnvironment]:
        nonlocal left
        async with resolver(*args, **kwargs) as result:
            # Its next read fails, then the first two tries at recording that.
            await setup._engine.dispose()
            left = 3
            yield result

    resolver = acme.fake.packages.prepare
    monkeypatch.setattr(acme.fake.packages, "prepare", dropped)
    monkeypatch.setattr(prepare, "RECORD_AGAIN", (0.0, 0.0, 0.0))
    event.listen(setup._engine.sync_engine, "do_connect", refuse)

    await _change(setup, acme, sum_task)
    await setup.settle()

    assert left == 0
    state = await _preparation(setup, acme, sum_task)
    assert (state.status, state.reason) == ("refused", prepare.FAILED)


async def test_a_preparation_whose_last_commit_fails_is_refused(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    commit = AsyncSession.commit

    async def lost(self: AsyncSession) -> None:
        # Only the transaction that wrote it reads it as ready.
        latest = select(EnvironmentPreparation.status).order_by(
            EnvironmentPreparation.created_at.desc()
        )
        if made and await self.scalar(latest.limit(1)) == "ready":
            raise OperationalError("COMMIT", {}, psycopg.OperationalError("connection lost"))
        await commit(self)

    made = False
    monkeypatch.setattr(AsyncSession, "commit", lost)
    await _change(setup, acme, sum_task)
    made = True
    await setup.settle()

    state = await _preparation(setup, acme, sum_task)
    assert (state.status, state.reason) == ("refused", prepare.FAILED)


async def test_waiting_for_room_does_not_count_toward_a_preparations_time(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _published(setup, acme, sum_task, "islands")
    room = asyncio.Semaphore(0)
    limit = prepare.LIMIT
    monkeypatch.setattr(prepare, "ROOM", room)
    monkeypatch.setattr(prepare, "LIMIT", timedelta(seconds=0.05))
    await _change(setup, acme, sum_task)
    await asyncio.sleep(0.2)
    # A limit counted from before the wait has passed by now. One counted from
    # here is the whole of it, so the work is never short of time.
    monkeypatch.setattr(prepare, "LIMIT", limit)
    room.release()

    await setup.settle()

    state = await _preparation(setup, acme, sum_task)
    assert state.status == "ready", state.reason


@pytest.mark.parametrize(
    "asked",
    [
        {"cobol": {}},
        {"python": {"index-url": "https://elsewhere.test"}},
        {"cpp": {"packages": ["numpy"]}},
    ],
)
def test_only_supported_languages_and_registry_keys_are_accepted(
    asked: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        Environment.model_validate(asked)


async def test_a_workflows_own_packages_are_locked_in_its_own_set_and_only_its_checker_reads_them(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    held = built_in("unicon/classic@v6")[1]
    request = held["request.yaml"] + b"environment:\n  python:\n    packages: [six]\n"
    made = await acme.fake.workflows.create_workflow(
        PLATFORM, "unicon", "packaged", _workflow_files({**held, "request.yaml": request})
    )
    await acme.fake.workflows.create_workflow_version(PLATFORM, made, "v1")
    await _published(
        setup,
        acme,
        sum_task,
        "islands",
        text=TASKS["islands"][0].replace("unicon/islands@v1", "unicon/packaged@v1"),
    )
    publication = (await acme.fake.workspaces.list_publications(sum_task))[-1]
    lock = await _lock(setup, sum_task, publication.version)
    assert lock is not None
    own = own_set(Environment.model_validate({"python": {"packages": ["six"]}}))
    assert set(lock.sets) == {TASK_SET, own}
    for platform in PLATFORMS:
        assert lock.sets[own][platform]["python"].asked == {"packages": ["six"]}
        assert lock.sets[TASK_SET][platform]["python"].asked == {}
    repo = acme.fake.state.repos[("acme", "spring.sum.task")]
    built = load_yaml(repo.files[SAVE_PATH])
    assert isinstance(built, dict)
    (job,) = built["jobs"].values()
    env = next(
        step["env"] for step in job["steps"] if "env" in step and "PORT_language" in step["env"]
    )
    assert exact_json.loads(env["PORT_environment"]) == {"task": "/lock.json", "set": own}

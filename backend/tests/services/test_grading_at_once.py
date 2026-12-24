"""Two things done to one grading, or to the gradings of one task, at the
same moment, on real Postgres. One side is held inside its call to Forgejo or
under a lock while the other runs, so each test meets the moment it is about.
"""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update

from tests.services.conftest import SPRING, Acme, reached, signed_in, upload
from tests.services.test_programs import _reported, _scoring_save
from tests.services.test_publication_checks import (
    BEFORE_CLOSE,
    _checked,
    _checked_again,
    _rows,
    _submit,
    _v2,
)
from tests.services.test_read_artifacts import (
    CODE,
    Islands,
    _batch,
    _built,
    _over,
    _row,
    _save,
    _step,
    _uploaded,
)
from tests.services.test_run_task_saves import TASKS
from tests.services.test_sweep import _queued
from unicon.adapters.ids import parse_task
from unicon.db.tables import Grading, StepOutput
from unicon.domain.errors import Rejected, SubmissionLimit
from unicon.domain.grading import DONE_STATUSES, START_WAIT, UNFINISHED, GradingStatus
from unicon.domain.ids import PipelineId, TaskId
from unicon.domain.publication_record import write_note
from unicon.domain.run_plan import PipelineKind
from unicon.domain.submissions import SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import events, grading, locks, submissions
from unicon.services.grading import looking, publication_checks, sweep
from unicon.services.grading.rows import find
from unicon.services.grading.starting import STARTS_AT_ONCE
from unicon.services.publications import contestant_view
from unicon.settings import Settings
from unicon.testing import APP_URL, FORGEJO_URL, FakeClock, register_contestant, settings_for_tests

HELD = 1.0
"""Seconds one side is given to finish or to come to wait for the other."""


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        retry_failed=True,
    )


class HeldStart:
    """The first start held inside its call to Forgejo until `go_on`."""

    def __init__(self, acme: Acme, monkeypatch: pytest.MonkeyPatch) -> None:
        self.starting, self.go_on = asyncio.Event(), asyncio.Event()
        real = acme.fake.ci.grading.start

        async def held(*given: Any) -> Any:
            if not self.starting.is_set():
                self.starting.set()
                await self.go_on.wait()
            return await real(*given)

        monkeypatch.setattr(acme.fake.ci.grading, "start", held)

    async def meets(self, first: Awaitable[Any], second: Callable[[], Awaitable[Any]]) -> None:
        """`first` is in its call to Forgejo when `second` begins, and stays
        there until `second` ended or waits."""
        one = asyncio.ensure_future(first)
        await asyncio.wait_for(self.starting.wait(), timeout=10)
        other = asyncio.ensure_future(second())
        await asyncio.wait({other}, timeout=HELD)
        self.go_on.set()
        await asyncio.gather(one, other)


def _together(acme: Acme, monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    """The first `count` reads of a pipeline's artifacts wait for each other,
    so what follows them happens at once."""
    real = acme.fake.ci.grading.artifacts
    all_here = asyncio.Event()
    here = 0

    async def waiting(*given: Any) -> Any:
        nonlocal here
        here += 1
        if here == count:
            all_here.set()
        with suppress(TimeoutError):
            await asyncio.wait_for(all_here.wait(), timeout=HELD)
        return await real(*given)

    monkeypatch.setattr(acme.fake.ci.grading, "artifacts", waiting)


async def _start(setup: Setup, row: uuid.UUID) -> None:
    async with setup.unit_of_work() as ctx:
        await grading.start(ctx, row)


async def _contestant(setup: Setup, acme: Acme, task: TaskId, user: int) -> Callable[[], Any]:
    """Someone new in the contest, about to submit to the task."""
    await register_contestant(setup, SPRING, user)
    session = await signed_in(setup, acme.fake, user)
    return await _about_to_submit(setup, acme, task, session)


async def _about_to_submit(
    setup: Setup, acme: Acme, task: TaskId, session: Any
) -> Callable[[], Any]:
    made = await upload(setup, acme.fake, session, task, CODE, input="code")
    seen = await reached(setup, session, task)
    return lambda: submissions.submit(
        setup,
        seen,
        {"code": SubmittedInput(uploads=(made.id,)), "language": SubmittedInput(value="python")},
        idempotency_key=uuid.uuid4().hex,
    )


async def _swept(setup: Setup) -> None:
    await sweep(setup)
    await setup.settle()


def _going(acme: Acme) -> list[PipelineId]:
    return [
        pipeline
        for pipeline, held in acme.fake.ci.pipelines.items()
        if held.status not in DONE_STATUSES
    ]


async def _pushed(setup: Setup, row: uuid.UUID) -> None:
    """Forgejo's event that the row's pipeline ended, let in and handed on."""
    found = await _row(setup, row)
    task = parse_task(found.task_id)
    status = setup.adapters.ci.pipelines[PipelineId(str(found.pipeline_id))].status  # type: ignore[attr-defined]
    body = {
        "action": status,
        "run": {
            "id": int(str(found.pipeline_id)),
            "status": status,
            "repository": {"name": task.repo, "owner": {"login": task.org}},
        },
    }
    await events.publish(setup, f"workflow_run_{status}", json.dumps(body).encode())
    await setup.settle()


async def _attempts(setup: Setup, pipeline: PipelineKind) -> list[tuple[int, str]]:
    return [(row.attempt, row.status) for row in await _rows(setup, pipeline)]


@pytest.mark.parametrize("took", [timedelta(0), START_WAIT], ids=["at once", "a slow Forgejo"])
async def test_two_starts_of_one_row_start_one_pipeline(
    setup: Setup,
    acme: Acme,
    spring: str,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    took: timedelta,
) -> None:
    islands = await _checked(setup, acme)
    row = await _queued(setup, acme, islands)
    acme.fake.reset_calls()

    async def again() -> None:
        clock.advance(took)
        await _start(setup, row)

    await HeldStart(acme, monkeypatch).meets(_start(setup, row), again)

    after = await _row(setup, row)
    assert after.status == GradingStatus.DISPATCHED
    assert _going(acme) == [after.pipeline_id]
    assert len(acme.fake.calls_to("start")) == 1


async def test_a_start_refused_while_another_succeeds_leaves_the_grading_going(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    row = await _queued(setup, acme, islands)
    held = HeldStart(acme, monkeypatch)
    after_it = acme.fake.ci.grading.start
    starts = 0

    async def refused_once(*given: Any) -> Any:
        nonlocal starts
        starts += 1
        first = starts == 1
        made = await after_it(*given)
        if first:
            await acme.fake.ci.grading.cancel(islands.task, made)
            raise Rejected("no")
        return made

    monkeypatch.setattr(acme.fake.ci.grading, "start", refused_once)
    await held.meets(_start(setup, row), lambda: _start(setup, row))
    await setup.settle()

    after = await _row(setup, row)
    assert (after.status, after.error) == (GradingStatus.DISPATCHED, None)
    assert _going(acme) == [after.pipeline_id]


async def test_a_start_that_meets_a_row_someone_holds_goes_on_once_it_is_let_go(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    row = await _queued(setup, acme, islands)

    async with setup.unit_of_work() as holding:
        await find(holding, row, lock=True)
        starting = asyncio.create_task(_start(setup, row))
        await asyncio.wait({starting}, timeout=HELD)
        assert not starting.done()
    await starting

    assert (await _row(setup, row)).status == GradingStatus.DISPATCHED


async def test_a_submit_answers_while_every_start_hangs_and_starts_before_a_rejudges_others(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    for _ in range(STARTS_AT_ONCE + 2):
        await _queued(setup, acme, islands)
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(update(Grading).values(status=GradingStatus.SYSTEM_ERROR))
    submit = await _contestant(setup, acme, islands.task, 8)
    asked: list[uuid.UUID] = []
    answers = asyncio.Semaphore(0)
    real = acme.fake.ci.grading.start

    async def hanging(dispatch: Any, given: Any) -> Any:
        asked.append(dispatch.grading)
        await answers.acquire()
        return await real(dispatch, given)

    async def asked_for(count: int) -> None:
        async with asyncio.timeout(10):
            while len(asked) < count:
                await asyncio.sleep(0.01)

    monkeypatch.setattr(acme.fake.ci.grading, "start", hanging)
    await grading.rejudge(setup, acme.ada, islands.task)
    await asked_for(STARTS_AT_ONCE)

    submitted = await asyncio.wait_for(submit(), timeout=5)
    answers.release()
    await asked_for(STARTS_AT_ONCE + 1)

    assert asked[STARTS_AT_ONCE] == submitted.grading.id
    for _ in range(STARTS_AT_ONCE + 2):
        answers.release()
    await setup.settle()
    assert (await _row(setup, submitted.grading.id)).status == GradingStatus.DISPATCHED
    assert len(asked) == STARTS_AT_ONCE + 3


class _Killed(Exception):
    """The process stopping in the middle of a start."""


async def test_a_crash_between_starting_a_pipeline_and_keeping_its_id_leaves_one_going(
    setup: Setup,
    acme: Acme,
    spring: str,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    islands = await _checked(setup, acme)
    row = await _queued(setup, acme, islands)
    real = acme.fake.ci.grading.start

    async def killed(*given: Any) -> None:
        await real(*given)
        raise _Killed

    monkeypatch.setattr(acme.fake.ci.grading, "start", killed)
    with pytest.raises(_Killed):
        await _start(setup, row)
    monkeypatch.undo()
    assert (await _row(setup, row)).status == GradingStatus.QUEUED
    [first] = _going(acme)

    clock.advance(START_WAIT)
    await _swept(setup)

    after = await _row(setup, row)
    assert after.status == GradingStatus.DISPATCHED
    assert _going(acme) == [after.pipeline_id]
    assert after.pipeline_id != first


async def test_a_rejudge_during_a_start_leaves_the_new_attempts_pipeline_alone_going(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    await _checked_again(setup, acme)
    # Queued against the publication before, so the rejudge replaces it.
    row = await _queued(setup, acme, islands)

    await HeldStart(acme, monkeypatch).meets(
        _start(setup, row), lambda: grading.rejudge(setup, acme.ada, islands.task)
    )
    await setup.settle()

    replaced, newest = await _rows(setup, "grading")
    assert (replaced.id, replaced.status) == (row, GradingStatus.CANCELLED)
    assert newest.status == GradingStatus.DISPATCHED
    assert _going(acme) == [newest.pipeline_id]


async def test_a_save_that_replaces_a_check_during_its_start_leaves_its_own_pipeline_going(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    checker = {"task.yaml": (await _v2(acme, islands)).encode()}
    typo = {"statement.md": b"# Islands, typo fixed\n"}

    await HeldStart(acme, monkeypatch).meets(
        _save(setup, acme, islands.task, checker), lambda: _save(setup, acme, islands.task, typo)
    )
    await setup.settle()

    _, replaced, newest = await _rows(setup, "save")
    assert replaced.status == GradingStatus.CANCELLED
    assert newest.status == GradingStatus.DISPATCHED
    assert _going(acme) == [newest.pipeline_id]


async def _graded(setup: Setup, acme: Acme) -> tuple[Islands, uuid.UUID]:
    """A submission of islands whose pipeline ran and ended, not yet read."""
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _step(setup, acme, row.id, "grading", "solution", _batch())
    await _step(setup, acme, row.id, "grading", "compare", _batch(score=True))
    await _uploaded(setup, row.id, "grading")
    return islands, row.id


async def test_forgejos_event_alone_ends_a_grading(setup: Setup, acme: Acme, spring: str) -> None:
    _, row = await _graded(setup, acme)

    await _pushed(setup, row)

    assert (await _row(setup, row)).status == GradingStatus.DONE


class _OfAnotherProcess(set[uuid.UUID]):
    """What this process reads, as another process does not see it."""

    def __contains__(self, _: object) -> bool:
        return False


@pytest.fixture
def two_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(looking, "_reading", _OfAnotherProcess())


async def test_the_event_and_the_sweep_download_a_pipelines_artifacts_once(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, row = await _graded(setup, acme)
    real = acme.fake.ci.grading.artifact_zip
    reading, go_on = asyncio.Event(), asyncio.Event()
    asked: list[int] = []

    async def held(task: TaskId, artifact: int) -> Any:
        asked.append(artifact)
        reading.set()
        await go_on.wait()
        async for chunk in real(task, artifact):
            yield chunk

    monkeypatch.setattr(acme.fake.ci.grading, "artifact_zip", held)
    pushed = asyncio.create_task(_pushed(setup, row))
    await asyncio.wait_for(reading.wait(), timeout=10)
    sweeping = asyncio.create_task(sweep(setup))
    await asyncio.wait({sweeping}, timeout=HELD)
    go_on.set()
    await asyncio.gather(pushed, sweeping)

    assert sorted(asked) == sorted(set(asked))
    assert (await _row(setup, row)).status == GradingStatus.DONE


@pytest.mark.usefixtures("two_processes")
async def test_the_event_and_the_sweep_reading_one_pipeline_end_it_once(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, row = await _graded(setup, acme)
    _together(acme, monkeypatch, 2)

    await asyncio.gather(_pushed(setup, row), _swept(setup))

    assert (await _row(setup, row)).status == GradingStatus.DONE
    async with setup.unit_of_work() as ctx:
        kept = await ctx.db.scalar(
            select(func.count()).select_from(StepOutput).where(StepOutput.grading_id == row)
        )
    # One batch of four runs for each of its two steps.
    assert kept == 8


@pytest.mark.usefixtures("two_processes")
async def test_the_event_and_the_sweep_reading_one_failure_retry_it_once(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _over(setup, row.id)
    _together(acme, monkeypatch, 2)

    await asyncio.gather(_pushed(setup, row.id), _swept(setup))

    assert await _attempts(setup, "grading") == [
        (1, GradingStatus.SYSTEM_ERROR),
        (2, GradingStatus.QUEUED),
    ]


async def test_a_failure_that_ends_while_a_save_holds_the_task_is_seen_with_its_retry(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _over(setup, row.id)

    async with setup.unit_of_work() as saving:
        await locks.hold_task(saving, islands.task)
        sweeping = asyncio.create_task(_swept(setup))
        await asyncio.wait({sweeping}, timeout=HELD)
        [(_, during)] = await _attempts(setup, "grading")
    await sweeping

    assert during in UNFINISHED
    assert await _attempts(setup, "grading") == [
        (1, GradingStatus.SYSTEM_ERROR),
        (2, GradingStatus.QUEUED),
    ]


async def test_the_last_scores_of_a_save_ending_together_end_the_save_once(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock.set(BEFORE_CLOSE)
    _, save = await _scoring_save(setup, acme)
    await _uploaded(setup, save.id, "save")
    await _swept(setup)
    means = {1: 0.75, 2: 0.0, 3: 0.5}
    scores = await _rows(setup, "score")
    for score in scores:
        assert score.scored_check is not None
        await _step(
            setup, acme, score.id, "score", "exec-mean", _reported(means[score.scored_check])
        )
        await _uploaded(setup, score.id, "score")
    _together(acme, monkeypatch, len(scores))

    await _swept(setup)

    ended = await _row(setup, save.id)
    assert ended.status == GradingStatus.DONE and ended.result is not None
    assert [check["passed"] for check in ended.result["checks"]] == [True, True, True]
    assert ended.live_at is not None


async def test_a_check_that_ends_while_the_next_publication_is_made_never_goes_live(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The save has compared itself with what contestants are graded on, which
    so has to stay as it was until the save is done."""
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    _, second = await _rows(setup, "save")
    await _step(setup, acme, second.id, "save", "build-compare", _built())
    await _uploaded(setup, second.id, "save")
    published, go_on = asyncio.Event(), asyncio.Event()
    queue_save = publication_checks.queue_save

    async def held(*given: Any) -> Any:
        published.set()
        await go_on.wait()
        return await queue_save(*given)

    monkeypatch.setattr(publication_checks, "queue_save", held)
    saving = asyncio.create_task(
        _save(setup, acme, islands.task, {"statement.md": b"# Islands, typo fixed\n"})
    )
    await asyncio.wait_for(published.wait(), timeout=10)
    sweeping = asyncio.create_task(_swept(setup))
    await asyncio.wait({sweeping}, timeout=HELD)
    async with setup.unit_of_work() as ctx:
        during = await contestant_view.live(ctx, islands.task)
    go_on.set()
    await asyncio.gather(saving, sweeping)
    await setup.settle()

    assert [each.id for each in during] == [islands.publication]
    _, replaced, third = await _rows(setup, "save")
    assert (replaced.status, replaced.live_at) == (GradingStatus.CANCELLED, None)
    await _checked_again(setup, acme)
    # Graded again once, against the third.
    assert [row.publication_id for row in await _rows(setup, "grading")] == [
        islands.publication,
        third.publication_id,
    ]


async def test_a_submit_under_way_when_a_check_passes_is_graded_against_what_it_checked(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The submit read which publication contestants are graded on, and the
    check's regrade finds only the submissions committed before it."""
    islands = await _checked(setup, acme)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    _, second = await _rows(setup, "save")
    await _step(setup, acme, second.id, "save", "build-compare", _built())
    await _uploaded(setup, second.id, "save")
    submit = await _contestant(setup, acme, islands.task, 8)
    submitting, go_on = asyncio.Event(), asyncio.Event()
    real = acme.fake.workspaces.record_submission

    async def held(*given: Any, **kwargs: Any) -> Any:
        submitting.set()
        await go_on.wait()
        return await real(*given, **kwargs)

    monkeypatch.setattr(acme.fake.workspaces, "record_submission", held)
    submitted = asyncio.create_task(submit())
    await asyncio.wait_for(submitting.wait(), timeout=10)
    sweeping = asyncio.create_task(_swept(setup))
    await asyncio.wait({sweeping}, timeout=HELD)
    go_on.set()
    await asyncio.gather(submitted, sweeping)
    await setup.settle()

    assert (await _row(setup, second.id)).live_at is not None
    assert [(row.publication_id, row.attempt) for row in await _rows(setup, "grading")] == [
        (islands.publication, 1),
        (second.publication_id, 2),
    ]


async def test_a_check_that_passes_after_a_save_died_published_grades_against_the_newest(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    _, second = await acme.fake.workspaces.list_publications(islands.task)
    # One that needs no check is the task's as soon as Forgejo has it.
    third = await acme.fake.workspaces.publish(
        islands.task, second.version, write_note(True, ("checks",), {})
    )

    await _checked_again(setup, acme)

    first, again = await _rows(setup, "grading")
    assert (first.status, again.publication_id) == (GradingStatus.CANCELLED, third)
    assert again.status == GradingStatus.DISPATCHED


async def test_a_submit_at_the_limit_finds_no_room_while_an_earlier_failure_is_retried(
    setup: Setup,
    acme: Acme,
    spring: str,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    islands = await _checked(setup, acme, TASKS["islands"][0].replace("max: 50", "max: 1"))
    session = await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _over(setup, row.id)
    clock.advance(timedelta(seconds=31))
    submitted = await _about_to_submit(setup, acme, islands.task, session)
    submitting, go_on = asyncio.Event(), asyncio.Event()
    listing = acme.fake.workspaces.list_submissions

    async def held(*given: Any) -> Any:
        """The submit holds its place in line and has not counted yet."""
        submitting.set()
        await go_on.wait()
        return await listing(*given)

    monkeypatch.setattr(acme.fake.workspaces, "list_submissions", held)
    submit = asyncio.create_task(submitted())
    await asyncio.wait_for(submitting.wait(), timeout=10)
    sweeping = asyncio.create_task(_swept(setup))
    await asyncio.wait({sweeping}, timeout=HELD)
    go_on.set()

    with pytest.raises(SubmissionLimit):
        await submit
    await sweeping
    assert await _attempts(setup, "grading") == [
        (1, GradingStatus.SYSTEM_ERROR),
        (2, GradingStatus.QUEUED),
    ]

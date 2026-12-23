"""The sweep of the gradings: how it ends each by what Forgejo says of its
pipeline, starts the queued ones, and drops the tokens of the ended ones.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from importlib import import_module
from typing import Any

import pytest
from sqlalchemy import select, text

from forge.adapters.fakes import FakeAdapters
from forge.db.engine import PoolSize
from forge.db.tables import Grading
from forge.domain.errors import Forbidden, PortError, Rejected, Unavailable
from forge.domain.grading import (
    GONE,
    NEVER_BEGAN,
    START_WAIT,
    GradingStatus,
)
from forge.domain.ids import PipelineId, TaskId
from forge.domain.keys import key_from_name
from forge.runtime.setup import Setup
from forge.services.grading import look, start, sweep
from forge.services.grading.read_artifacts import NOTHING
from forge.services.grading.records import REFUSED, UNREAD_PIPELINE
from forge.services.grading.rows import find, finish
from forge.settings import Settings
from forge.testing import APP_URL, CALLBACK_PATH, FORGEJO_URL, FakeClock, logged, settings_for_tests
from tests.services.conftest import Acme
from tests.services.test_read_artifacts import (
    Islands,
    _grading,
    _islands,
    _row,
    _row_of,
    _saved,
    _submitted,
)


@pytest.fixture
async def islands(setup: Setup, acme: Acme, spring: str) -> Islands:
    return await _islands(setup, acme)


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        retry_failed=True,
    )


async def _dispatched(setup: Setup, acme: Acme, islands: Islands) -> tuple[uuid.UUID, PipelineId]:
    await _saved(setup, acme, islands)
    row = await _grading(setup, acme, islands)
    found = await _row(setup, row)
    assert found.pipeline_id is not None
    return row, PipelineId(found.pipeline_id)


async def _swept(setup: Setup) -> None:
    await sweep(setup)
    await setup.settle()


async def _attempts(setup: Setup, row: uuid.UUID) -> list[Grading]:
    first = await _row(setup, row)
    async with setup.unit_of_work() as ctx:
        return list(
            await ctx.db.scalars(
                select(Grading)
                .where(Grading.submission_id == first.submission_id)
                .order_by(Grading.attempt)
            )
        )


async def test_a_row_whose_run_a_machine_began_is_running_from_its_start(
    setup: Setup, acme: Acme, islands: Islands, clock: FakeClock
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    clock.advance(timedelta(seconds=30))
    taken = clock.now()
    acme.fake.ci.begin(run)
    clock.advance(timedelta(seconds=10))

    await _swept(setup)

    found = await _row(setup, row)
    assert (found.status, found.started_at) == (GradingStatus.RUNNING, taken)


async def test_a_queued_grading_whose_start_was_lost_is_started_by_the_sweep(
    setup: Setup, acme: Acme, islands: Islands, clock: FakeClock
) -> None:
    await _saved(setup, acme, islands)
    row = await _queued(setup, acme, islands)

    clock.advance(START_WAIT - timedelta(seconds=1))
    await _swept(setup)
    assert (await _row(setup, row)).status == GradingStatus.QUEUED
    clock.advance(timedelta(seconds=1))
    await _swept(setup)

    found = await _row(setup, row)
    assert (found.status, found.error) == (GradingStatus.DISPATCHED, None)
    assert found.pipeline_id is not None


async def test_a_pass_starts_at_most_its_share_of_lost_starts_oldest_first(
    setup: Setup,
    acme: Acme,
    islands: Islands,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _saved(setup, acme, islands)
    rows = []
    for _ in range(3):
        rows.append(await _queued(setup, acme, islands))
        clock.advance(timedelta(seconds=1))
    monkeypatch.setattr(import_module("forge.services.grading.sweep"), "STARTS_A_PASS", 2)
    clock.advance(START_WAIT)

    await _swept(setup)

    assert [(await _row(setup, row)).status for row in rows] == [
        GradingStatus.DISPATCHED,
        GradingStatus.DISPATCHED,
        GradingStatus.QUEUED,
    ]
    await _swept(setup)
    assert (await _row(setup, rows[2])).status == GradingStatus.DISPATCHED


async def test_starts_that_always_fail_never_keep_the_others_from_their_turn(
    setup: Setup,
    acme: Acme,
    islands: Islands,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _saved(setup, acme, islands)
    failing = [await _queued(setup, acme, islands) for _ in range(2)]
    clock.advance(timedelta(seconds=1))
    other = await _queued(setup, acme, islands)
    real = acme.fake.ci.grading.start

    async def some(dispatch: Any, given: Any) -> Any:
        if dispatch.grading in failing:
            raise Unavailable("Forgejo answered 500")
        return await real(dispatch, given)

    monkeypatch.setattr(acme.fake.ci.grading, "start", some)
    monkeypatch.setattr(import_module("forge.services.grading.sweep"), "STARTS_A_PASS", 2)
    clock.advance(START_WAIT)

    await _swept(setup)
    assert (await _row(setup, other)).status == GradingStatus.QUEUED
    await _swept(setup)

    assert (await _row(setup, other)).status == GradingStatus.DISPATCHED
    assert {(await _row(setup, row)).status for row in failing} == {GradingStatus.QUEUED}


async def _queued(setup: Setup, acme: Acme, islands: Islands) -> uuid.UUID:
    """A grading of a new submission of islands left `queued`, as a start
    that never ran leaves it."""
    workspace, made = await _submitted(acme, islands)
    async with setup.unit_of_work() as ctx:
        row = Grading(
            task_id=islands.task,
            submission=_row_of(islands, workspace, made),
            publication_id=islands.publication,
            attempt=1,
            status=GradingStatus.QUEUED,
            queued_at=ctx.now,
        )
        ctx.db.add(row)
        await ctx.db.flush()
        return row.id


async def test_a_run_no_machine_took_waits_until_the_ci_cancels_it(
    setup: Setup, acme: Acme, islands: Islands, clock: FakeClock
) -> None:
    row, run = await _dispatched(setup, acme, islands)

    clock.advance(timedelta(hours=30))
    await _swept(setup)
    assert (await _row(setup, row)).status == GradingStatus.DISPATCHED
    acme.fake.ci.end(run, "cancelled")
    await _swept(setup)

    first, retry = await _attempts(setup, row)
    assert (first.status, first.error) == (GradingStatus.SYSTEM_ERROR, NEVER_BEGAN)
    assert retry.automatic


NOTHING_SOLUTION = NOTHING.format(step="solution")
"""Why a grading of islands whose run uploaded nothing ends."""


async def test_a_run_that_began_keeps_running_however_long_it_is_quiet(
    setup: Setup, acme: Acme, islands: Islands, clock: FakeClock
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.begin(run)

    clock.advance(timedelta(hours=30))
    await _swept(setup)

    assert (await _row(setup, row)).status == GradingStatus.RUNNING
    assert run not in [each.arguments["pipeline"] for each in acme.fake.calls_to("artifacts")]


async def test_a_run_whose_machine_died_ends_and_is_cancelled_and_retried(
    setup: Setup, acme: Acme, islands: Islands
) -> None:
    # Nobody reads the row: the sweep alone settles it and starts its retry.
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.begin(run)

    acme.fake.ci.strand(run)
    await _swept(setup)

    first, retry = await _attempts(setup, row)
    assert (first.status, first.error) == (GradingStatus.SYSTEM_ERROR, NOTHING_SOLUTION)
    assert retry.automatic and retry.status == GradingStatus.DISPATCHED
    assert acme.fake.ci.pipelines[run].status == "cancelled"
    await _swept(setup)
    assert len(await _attempts(setup, row)) == 2


@pytest.mark.parametrize("status", ["success", "failure", "cancelled", "skipped"])
@pytest.mark.parametrize("began", [True, False])
async def test_a_run_that_reads_done_is_settled_at_once(
    setup: Setup, acme: Acme, islands: Islands, status: str, began: bool
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    if began:
        acme.fake.ci.begin(run)

    acme.fake.ci.end(run, status)
    await _swept(setup)

    first, retry = await _attempts(setup, row)
    assert (first.status, first.error) == (
        GradingStatus.SYSTEM_ERROR,
        NOTHING_SOLUTION if began else NEVER_BEGAN,
    )
    assert retry.automatic


@pytest.mark.parametrize("status", ["running", "blocked", "waiting"])
async def test_a_run_not_done_is_not_read(
    setup: Setup, acme: Acme, islands: Islands, status: str
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.begin(run)

    acme.fake.ci.end(run, status)
    await _swept(setup)

    assert (await _row(setup, row)).status == GradingStatus.RUNNING
    assert run not in [each.arguments["pipeline"] for each in acme.fake.calls_to("artifacts")]


async def test_a_run_the_ci_no_longer_has_is_gone(
    setup: Setup, acme: Acme, islands: Islands
) -> None:
    row, run = await _dispatched(setup, acme, islands)

    acme.fake.ci.forget(run)
    await _swept(setup)

    first, retry = await _attempts(setup, row)
    assert (first.status, first.error) == (GradingStatus.SYSTEM_ERROR, GONE)
    assert retry.automatic


@pytest.mark.parametrize(
    ("refusal", "reason"), [(Forbidden("no"), REFUSED), (Rejected("no"), UNREAD_PIPELINE)]
)
async def test_a_row_whose_run_the_ci_refuses_is_settled(
    setup: Setup,
    acme: Acme,
    islands: Islands,
    monkeypatch: pytest.MonkeyPatch,
    refusal: PortError,
    reason: str,
) -> None:
    row, _ = await _dispatched(setup, acme, islands)

    async def refused(*_: Any) -> Any:
        raise refusal

    monkeypatch.setattr(acme.fake.ci.grading, "pipeline_state", refused)
    await sweep(setup)

    found = await _row(setup, row)
    assert (found.status, found.error) == (GradingStatus.SYSTEM_ERROR, reason)


async def test_while_the_ci_does_not_answer_every_row_waits(
    setup: Setup, acme: Acme, islands: Islands, clock: FakeClock
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.begin(run)
    await sweep(setup)
    acme.fake.unavailable = True

    acme.fake.ci.end(run, "failure")
    await sweep(setup)
    assert (await _row(setup, row)).status == GradingStatus.RUNNING
    acme.fake.unavailable = False
    await sweep(setup)

    assert (await _row(setup, row)).error == NOTHING_SOLUTION


async def test_two_sweeps_at_once_settle_a_row_once(
    setup: Setup, acme: Acme, islands: Islands, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.end(run, "cancelled")

    await asyncio.gather(sweep(setup), sweep(setup))
    await setup.settle()

    settled = [each["grading"] for each in logged(caplog, "gradings.ended")]
    assert settled.count(str(row)) == 1
    first, retry = await _attempts(setup, row)
    assert (first.error, retry.automatic) == (NEVER_BEGAN, True)


async def test_a_row_whose_sweep_fails_leaves_the_others_settled(
    setup: Setup,
    acme: Acme,
    islands: Islands,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.pipelines[PipelineId("999")] = replace(
        acme.fake.ci.pipelines[run], task=TaskId("acme/spring/aaa")
    )
    async with setup.unit_of_work() as ctx:
        other = Grading(
            task_id="acme/spring/aaa",
            publication_id="acme/spring/aaa#1",
            pipeline="save",
            attempt=1,
            status=GradingStatus.DISPATCHED,
            queued_at=ctx.now,
            dispatched_at=ctx.now,
            pipeline_id="999",
        )
        ctx.db.add(other)
    asked = acme.fake.ci.grading.pipeline_state

    async def broken(task: TaskId, *rest: Any) -> Any:
        if task == islands.task:
            raise RuntimeError("broken")
        return await asked(task, *rest)

    monkeypatch.setattr(acme.fake.ci.grading, "pipeline_state", broken)
    acme.fake.ci.end(PipelineId("999"), "cancelled")
    await sweep(setup)

    assert (await _row(setup, row)).status == GradingStatus.DISPATCHED
    assert (await _row(setup, other.id)).error == NEVER_BEGAN


async def test_a_pass_asks_about_several_runs_at_once(
    setup: Setup, acme: Acme, islands: Islands, monkeypatch: pytest.MonkeyPatch
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.pipelines[PipelineId("999")] = replace(
        acme.fake.ci.pipelines[run], task=TaskId("acme/spring/aaa")
    )
    async with setup.unit_of_work() as ctx:
        other = Grading(
            task_id="acme/spring/aaa",
            publication_id="acme/spring/aaa#1",
            pipeline="save",
            attempt=1,
            status=GradingStatus.DISPATCHED,
            queued_at=ctx.now,
            dispatched_at=ctx.now,
            pipeline_id="999",
        )
        ctx.db.add(other)
    acme.fake.ci.begin(run)
    acme.fake.ci.begin(PipelineId("999"))
    asked = acme.fake.ci.grading.pipeline_state
    seen: list[TaskId] = []
    both = asyncio.Event()

    async def together(task: TaskId, *rest: Any) -> Any:
        # Answers only once both runs are asked about, as a CI does that is
        # slow to answer each.
        seen.append(task)
        if len(seen) == 2:
            both.set()
        try:
            async with asyncio.timeout(2):
                await both.wait()
        except TimeoutError:
            raise Unavailable("asked alone") from None
        return await asked(task, *rest)

    monkeypatch.setattr(acme.fake.ci.grading, "pipeline_state", together)
    await sweep(setup)

    assert (await _row(setup, row)).status == GradingStatus.RUNNING
    assert (await _row(setup, other.id)).status == GradingStatus.RUNNING


async def test_a_gradings_token_is_kept_while_it_runs_and_dropped_once_it_ends(
    setup: Setup, acme: Acme, islands: Islands
) -> None:
    row, run = await _dispatched(setup, acme, islands)
    assert set(acme.fake.ci.tokens) == {row}
    await _swept(setup)
    acme.fake.ci.begin(run)
    await _swept(setup)
    assert set(acme.fake.ci.tokens) == {row}

    acme.fake.ci.end(run, "failure")
    async with setup.unit_of_work() as ctx:
        await look(ctx, row)
    await setup.settle()

    first, retry = await _attempts(setup, row)
    assert first.status == GradingStatus.SYSTEM_ERROR
    assert set(acme.fake.ci.tokens) == {retry.id}


async def test_a_grading_ends_though_forgejo_does_not_delete_its_token_and_the_sweep_does(
    setup: Setup,
    acme: Acme,
    islands: Islands,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    row, run = await _dispatched(setup, acme, islands)
    acme.fake.ci.end(run, "failure")

    async def unanswered(*_: Any) -> Any:
        raise Unavailable("no answer")

    with monkeypatch.context() as patch:
        patch.setattr(acme.fake.ci.grading, "drop_token", unanswered)
        await _swept(setup)
    first, retry = await _attempts(setup, row)
    assert first.status == GradingStatus.SYSTEM_ERROR
    assert set(acme.fake.ci.tokens) == {row, retry.id}

    await _swept(setup)

    assert set(acme.fake.ci.tokens) == {retry.id}
    assert [each["grading"] for each in logged(caplog, "gradings.token_dropped")] == [str(row)]


async def test_a_token_left_after_a_crash_is_dropped_by_the_next_sweep(
    setup: Setup, acme: Acme, islands: Islands
) -> None:
    await _saved(setup, acme, islands)
    ended = await _grading(setup, acme, islands)
    async with setup.unit_of_work() as ctx:
        found = await find(ctx, ended, lock=True)
        assert found is not None
        finish(ctx, found, GradingStatus.CANCELLED)
    unknown = uuid.uuid4()
    acme.fake.ci.tokens[unknown] = replace(acme.fake.ci.tokens[ended])
    live = await _grading(setup, acme, islands)

    await _swept(setup)

    assert set(acme.fake.ci.tokens) == {live}


async def test_while_the_ci_does_not_list_tokens_every_token_is_kept(
    setup: Setup, acme: Acme, islands: Islands, caplog: pytest.LogCaptureFixture
) -> None:
    row, _ = await _dispatched(setup, acme, islands)
    async with setup.unit_of_work() as ctx:
        found = await find(ctx, row, lock=True)
        assert found is not None
        finish(ctx, found, GradingStatus.CANCELLED)
    acme.fake.unavailable = True

    await sweep(setup)

    assert set(acme.fake.ci.tokens) == {row}
    assert logged(caplog, "gradings.tokens_unread")


@asynccontextmanager
async def _one_connection(
    settings: Settings, fake: FakeAdapters, clock: FakeClock
) -> AsyncIterator[Setup]:
    one = Setup.build(
        settings,
        callback_path=CALLBACK_PATH,
        adapters=fake,
        clock=clock,
        keys=key_from_name,
        pool=PoolSize(kept=1, overflow=0, wait=timedelta(seconds=1)),
    )
    try:
        yield one
    finally:
        await one.stop()


def _needs_a_connection(
    one: Setup, monkeypatch: pytest.MonkeyPatch, port: object, name: str
) -> list[object]:
    """The first ask of `name` answers only while `one`'s connection is free.
    Later ones may come once the row is held."""
    real = getattr(port, name)
    asked: list[object] = []

    async def needing(*args: Any, **kwargs: Any) -> Any:
        if not asked:
            asked.append(args)
            async with one.unit_of_work() as other:
                await other.db.execute(text("select 1"))
        return await real(*args, **kwargs)

    monkeypatch.setattr(port, name, needing)
    return asked


async def test_starting_and_reading_a_run_hold_no_connection_while_forgejo_answers(
    setup: Setup,
    acme: Acme,
    islands: Islands,
    settings: Settings,
    fake: FakeAdapters,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Several rows are started and read at once, so one that kept its
    # connection while Forgejo answered would hold the pool from the rest of
    # the platform.
    await _saved(setup, acme, islands)
    row = await _queued(setup, acme, islands)
    async with _one_connection(settings, fake, clock) as one:
        with monkeypatch.context() as patch:
            asked = _needs_a_connection(one, patch, acme.fake.workspaces, "list_publications")
            async with one.unit_of_work() as ctx:
                await start(ctx, row)
        assert asked
    pipeline = (await _row(setup, row)).pipeline_id
    assert pipeline is not None
    acme.fake.ci.begin(PipelineId(pipeline))
    acme.fake.ci.end(PipelineId(pipeline))

    async with _one_connection(settings, fake, clock) as one:
        state = _needs_a_connection(one, monkeypatch, acme.fake.ci.grading, "pipeline_state")
        read = _needs_a_connection(one, monkeypatch, acme.fake.workspaces, "list_publications")
        async with one.unit_of_work() as ctx:
            await look(ctx, row)

    assert state and read
    assert (await _row(setup, row)).status == GradingStatus.SYSTEM_ERROR

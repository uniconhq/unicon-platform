"""A grading that ends in `system_error` is tried again once by itself, a minute
later. A second failure waits for a manager.
"""

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    Entered,
    organiser,
    reached,
    released,
    retried,
    upload,
    write_contest,
)
from tests.services.test_read_artifacts import _report, _step, _to_run
from unicon.db.tables import Grading
from unicon.db.tables import Submission as SubmissionRow
from unicon.domain.errors import Conflict, Unavailable
from unicon.domain.grading import NEVER_BEGAN, QUEUED_LIMIT, START_WAIT, GradingStatus
from unicon.domain.ids import PipelineId
from unicon.domain.roles import Role, Scope
from unicon.domain.submission_state import SubmissionState
from unicon.domain.submissions import SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import grading, identity, submissions
from unicon.services.grading import attempts, ending, starting
from unicon.services.grading.read_artifacts import NOTHING
from unicon.services.grading.records import NO_ANSWER, NO_ANSWER_IN_A_DAY, NO_RUN
from unicon.settings import Settings
from unicon.testing import APP_URL, FORGEJO_URL, FakeClock, settings_for_tests

SOURCE = b"print(sum(map(int, input().split())))\n"
SUM = Scope("acme", "spring", "sum")


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        retry_failed=True,
    )


async def _submit(setup: Setup, acme: Acme, entered: Entered, key: str = "key-0001-aaaa") -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        {
            "code": SubmittedInput(uploads=(made.id,)),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key=key,
    )
    await setup.settle()


async def _rows(setup: Setup) -> list[Grading]:
    async with setup.unit_of_work() as ctx:
        return list(
            (
                await ctx.db.execute(
                    select(Grading)
                    .join(Grading.submission)
                    .where(Grading.pipeline != "save")
                    .order_by(SubmissionRow.number, Grading.attempt)
                )
            ).scalars()
        )


async def _first_step(setup: Setup, row: Grading) -> str:
    [first, *_] = await _to_run(setup, row.id, "grading")
    return first


async def _fail(setup: Setup, acme: Acme, row: Grading) -> GradingStatus:
    """The grading's first step wrote an `outputs.json` that does not read
    and the sweep read it, a system error, and whatever that started in
    the background has finished.
    """
    step = await _first_step(setup, row)
    await _step(setup, acme, row.id, "grading", step, lambda job: {"outputs.json": b"{"})
    status = await _report(setup, row.id, "grading")
    await setup.settle()
    return status


async def _told(setup: Setup, entered: Entered) -> Any:
    found = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    await setup.settle()
    assert found is not None
    return found


async def test_a_failure_the_ci_reports_is_retried_once_by_itself_a_minute_later(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    (first,) = await _rows(setup)

    assert await _fail(setup, acme, first) == GradingStatus.SYSTEM_ERROR

    # What failed it, such as file storage that is away, has a minute to pass.
    clock.advance(START_WAIT - timedelta(seconds=1))
    await _swept(setup)
    assert [row.status for row in await _rows(setup)] == [
        GradingStatus.SYSTEM_ERROR,
        GradingStatus.QUEUED,
    ]
    clock.advance(timedelta(seconds=1))
    await _swept(setup)

    old, new = await _rows(setup)
    assert (old.id, old.status, old.automatic) == (first.id, GradingStatus.SYSTEM_ERROR, False)
    assert (new.attempt, new.status, new.automatic) == (2, GradingStatus.DISPATCHED, True)
    assert new.publication_id == old.publication_id
    told = await _told(setup, entered)
    assert (told.attempt, told.status) == (2, SubmissionState.GRADING)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    listed = {
        entry.grading.attempt: entry.grading
        for entry in await grading.list_gradings(setup, manager, entered.task)
    }
    assert (listed[2].automatic, listed[1].automatic) == (True, False)


async def test_a_second_failure_waits_for_a_manager_and_reads_as_delayed(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    (first,) = await _rows(setup)
    await _fail(setup, acme, first)
    await retried(setup, clock)
    _, second = await _rows(setup)

    await _fail(setup, acme, second)

    assert [(row.attempt, row.status) for row in await _rows(setup)] == [
        (1, GradingStatus.SYSTEM_ERROR),
        (2, GradingStatus.SYSTEM_ERROR),
    ]
    told = await _told(setup, entered)
    assert (told.attempt, told.status, told.reason) == (2, SubmissionState.DELAYED, None)
    assert [(run["reports"], run["texts"]) for run in told.runs] == [([], {})]
    observer = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)
    assert (await grading.queue_depth(setup, observer, SPRING)).failed == 1
    # Reading it again starts nothing more.
    await _told(setup, entered)
    assert len(await _rows(setup)) == 2


async def test_managers_retry_as_often_as_they_like_each_attempt_retried_once_by_itself(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    (first,) = await _rows(setup)
    await _fail(setup, acme, first)
    await retried(setup, clock)
    _, second = await _rows(setup)
    await _fail(setup, acme, second)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)

    third = await grading.retry(setup, manager, second.id)
    await setup.settle()
    assert (third.attempt, third.automatic) == (3, False)
    *_, made = await _rows(setup)
    await _fail(setup, acme, made)
    await retried(setup, clock)

    *_, fourth = await _rows(setup)
    assert (fourth.attempt, fourth.status, fourth.automatic) == (
        4,
        GradingStatus.DISPATCHED,
        True,
    )
    await _fail(setup, acme, fourth)
    again = await grading.retry(setup, manager, fourth.id)
    await setup.settle()
    assert again.attempt == 5


async def test_a_grading_whose_run_the_ci_cancelled_is_retried_by_itself_saying_why(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    acme.fake.ci.abandon()

    # A read finds it waiting and starts nothing.
    assert (await _told(setup, entered)).status == SubmissionState.GRADING
    await _swept(setup)
    await retried(setup, clock)

    old, new = await _rows(setup)
    assert (old.status, old.error) == (GradingStatus.SYSTEM_ERROR, NEVER_BEGAN)
    assert (new.attempt, new.automatic, new.status) == (2, True, GradingStatus.DISPATCHED)
    assert (await _told(setup, entered)).status == SubmissionState.GRADING


async def test_a_run_that_failed_with_nothing_uploaded_is_retried_by_itself_once_swept(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await _submit(setup, acme, entered)
    (first,) = await _rows(setup)
    run = PipelineId(str(first.pipeline_id))
    step = await _first_step(setup, first)
    acme.fake.ci.begin(run)
    acme.fake.ci.end(run, "failure")

    await grading.sweep(setup)
    await setup.settle()

    old, new = await _rows(setup)
    assert (old.status, old.error) == (GradingStatus.SYSTEM_ERROR, NOTHING.format(step=step))
    assert (new.attempt, new.automatic) == (2, True)


async def test_a_start_forgejo_refuses_is_retried_a_minute_later(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    acme.fake.ci.refuse_starts = 1

    await _submit(setup, acme, entered)

    old, new = await _rows(setup)
    assert (old.status, old.error, old.pipeline_id) == (GradingStatus.SYSTEM_ERROR, NO_RUN, None)
    assert (new.attempt, new.automatic, new.status) == (2, True, GradingStatus.QUEUED)
    await _swept(setup)
    assert (await _rows(setup))[1].status == GradingStatus.QUEUED

    clock.advance(START_WAIT)
    await _swept(setup)

    _, started = await _rows(setup)
    assert (started.id, started.status) == (new.id, GradingStatus.DISPATCHED)
    assert acme.fake.ci.pipelines[PipelineId(str(started.pipeline_id))].dispatch.grading == new.id


@pytest.mark.parametrize("trouble", ["down", "answer_lost"])
async def test_a_grading_waits_while_forgejo_does_not_answer_and_starts_once_it_does(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    monkeypatch: pytest.MonkeyPatch,
    clock: FakeClock,
    trouble: str,
) -> None:
    """The next minute's sweep is enough, and only organisers read why it waits."""
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    with monkeypatch.context() as patched:
        if trouble == "down":
            patched.setattr(acme.fake.grading, "start", _down)
        else:
            acme.fake.ci.lose_start_answer = True
        await _submit(setup, acme, entered)
        [waiting] = await grading.list_gradings(setup, manager, entered.task)
        assert (waiting.grading.status, waiting.grading.error) == (GradingStatus.QUEUED, NO_ANSWER)
        told = await _told(setup, entered)
        assert (told.status, told.reason) == (SubmissionState.QUEUED, None)
        assert NO_ANSWER not in repr(told)

    clock.advance(START_WAIT)
    await _swept(setup)

    [started] = await _rows(setup)
    assert (started.attempt, started.status, started.error) == (1, GradingStatus.DISPATCHED, None)
    assert [
        str(pipeline_id)
        for pipeline_id, run in acme.fake.ci.pipelines.items()
        if run.dispatch.grading == started.id and run.status == "waiting"
    ] == [started.pipeline_id]


async def test_a_grading_forgejo_never_answers_for_ends_after_a_day_and_waits_for_a_manager(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    monkeypatch.setattr(acme.fake.grading, "start", _down)
    await _submit(setup, acme, entered)
    clock.advance(QUEUED_LIMIT - timedelta(seconds=1))
    await _swept(setup)
    [waiting] = await _rows(setup)
    assert waiting.status == GradingStatus.QUEUED

    clock.advance(START_WAIT)
    for _ in range(2):
        await _swept(setup)

    [ended] = await _rows(setup)
    assert (ended.attempt, ended.status, ended.error) == (
        1,
        GradingStatus.SYSTEM_ERROR,
        NO_ANSWER_IN_A_DAY,
    )
    await identity.current(entered.session.id, setup=setup)
    assert (await _told(setup, entered)).status == SubmissionState.DELAYED


async def test_the_day_is_counted_from_the_first_start_forgejo_did_not_answer(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    """One whose first start was lost with the process has not been refused
    for a day only because it is a day old."""
    with monkeypatch.context() as patched:
        patched.setattr(starting, "find", _nothing)
        await _submit(setup, acme, entered)
    monkeypatch.setattr(acme.fake.grading, "start", _down)

    clock.advance(QUEUED_LIMIT)
    await _swept(setup)
    [waiting] = await _rows(setup)
    assert (waiting.status, waiting.error) == (GradingStatus.QUEUED, NO_ANSWER)
    clock.advance(QUEUED_LIMIT)
    await _swept(setup)

    [ended] = await _rows(setup)
    assert (ended.status, ended.error) == (GradingStatus.SYSTEM_ERROR, NO_ANSWER_IN_A_DAY)


async def _nothing(*args: Any, **kwargs: Any) -> None:
    return None


async def _down(*args: Any, **kwargs: Any) -> None:
    raise Unavailable("the CI went away")


async def _swept(setup: Setup) -> None:
    await grading.sweep(setup)
    await setup.settle()


READERS = ["contestant's submission", "task's gradings", "queue depth"]


async def _read(setup: Setup, acme: Acme, entered: Entered, reader: str) -> None:
    observer = await organiser(setup, acme.fake, 7, SUM, Role.OBSERVER)
    match reader:
        case "contestant's submission":
            await _told(setup, entered)
        case "task's gradings":
            assert await grading.list_gradings(setup, observer, entered.task)
        case "queue depth":
            contest = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)
            await grading.queue_depth(setup, contest, SPRING)
        case _:
            raise AssertionError(reader)


@pytest.mark.parametrize("reader", READERS)
async def test_a_reader_after_a_pipeline_failed_changes_nothing_and_the_sweep_does(
    setup: Setup, acme: Acme, entered: Entered, reader: str
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await _submit(setup, acme, entered)
    acme.fake.ci.abandon()

    await _read(setup, acme, entered, reader)
    await setup.settle()
    assert [row.status for row in await _rows(setup)] == [GradingStatus.DISPATCHED]
    await _swept(setup)

    assert [(row.attempt, row.automatic) for row in await _rows(setup)] == [
        (1, False),
        (2, True),
    ]


async def test_a_managers_cancel_while_a_grading_ends_waits_and_finds_its_retry(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _submit(setup, acme, entered)
    (first,) = await _rows(setup)
    acme.fake.ci.abandon()
    ended, go_on = asyncio.Event(), asyncio.Event()
    real = attempts.next_attempt

    async def held(*args: Any, **kwargs: Any) -> Grading:
        ended.set()
        await go_on.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(ending, "next_attempt", held)
    sweeping = asyncio.create_task(_swept(setup))
    await asyncio.wait_for(ended.wait(), timeout=10)
    cancelling = asyncio.create_task(grading.cancel(setup, manager, first.id, "Ended."))
    await asyncio.wait({cancelling}, timeout=0.2)
    assert not cancelling.done()
    go_on.set()

    with pytest.raises(Conflict):
        await cancelling
    await sweeping
    assert [(row.attempt, row.status, row.cancel_reason) for row in await _rows(setup)] == [
        (1, GradingStatus.SYSTEM_ERROR, None),
        (2, GradingStatus.QUEUED, None),
    ]


async def test_each_new_attempt_starts_a_run_of_its_own(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    (first,) = await _rows(setup)
    await _fail(setup, acme, first)
    await retried(setup, clock)
    _, second = await _rows(setup)
    await _fail(setup, acme, second)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)

    await grading.retry(setup, manager, second.id)
    await setup.settle()

    rows = await _rows(setup)
    assert len({row.pipeline_id for row in rows}) == 3
    assert [
        acme.fake.ci.pipelines[PipelineId(str(row.pipeline_id))].dispatch.grading for row in rows
    ] == [row.id for row in rows]
    assert len(acme.fake.calls_to("start")) == 3

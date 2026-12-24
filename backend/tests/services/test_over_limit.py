"""The first `submissions.max` of a contestant's submissions to get a result
are the ones that count. A delayed submission uses up none while it waits,
and a new attempt of it with no room left ends over the limit at once.
"""

import asyncio
from contextlib import suppress
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.services.conftest import (
    SPRING,
    Acme,
    Entered,
    checked,
    organiser,
    reached,
    released,
    upload,
)
from unicon.db.tables import Grading
from unicon.db.tables import Submission as SubmissionRow
from unicon.domain.content import Edit
from unicon.domain.errors import ConfirmationRequired, SubmissionLimit
from unicon.domain.grading import GRADE_FILE, GradingStatus
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import PipelineId
from unicon.domain.roles import Role, Scope
from unicon.domain.run_task.show_rules import canonical, run_id_of
from unicon.domain.submission_state import SubmissionState
from unicon.domain.submissions import SubmittedInput
from unicon.domain.yaml_models import load_mapping
from unicon.runtime.setup import Setup
from unicon.services import grading, submissions
from unicon.services.grading import submission_limit
from unicon.services.tasks import save as task_save
from unicon.settings import Settings
from unicon.testing import (
    APP_URL,
    FORGEJO_URL,
    FakeClock,
    head_request,
    request_text,
    save_task,
    settings_for_tests,
)

SOURCE = b"print(sum(map(int, input().split())))\n"
SUM = Scope("acme", "spring", "sum")
FAILED: dict[str, Any] = {"status": "system_error", "error": "The checker crashed."}
SUM_RUN = run_id_of(canonical({"input": "1.in", "answer": "1.ans"}))
"""The id of sum's one run."""
GRADED: dict[str, Any] = {
    "status": "done",
    "result": {
        "schema_version": 6,
        "runs": [
            {
                "id": SUM_RUN,
                "key": {"input": "1.in", "answer": "1.ans"},
                "reports": {"score": 1},
                "texts": {},
            }
        ],
    },
}


async def _submit(setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, key: str) -> None:
    clock.advance(timedelta(seconds=31))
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


async def _with_most(setup: Setup, entered: Entered, most: int) -> bytes:
    request = load_mapping("task.yaml", await head_request(setup, entered.task))
    request["submissions"] = {"max": most}
    return request_text(request)


async def _most(setup: Setup, acme: Acme, entered: Entered, most: int) -> None:
    """The task's `submissions.max` set to `most` by ada's save, which she
    confirms, as every publishing save asks while the contest runs.
    """
    head = await acme.fake.content.list_files(PLATFORM, entered.task)
    saved = await save_task(
        setup,
        acme.ada,
        entered.task,
        {"task.yaml": Edit(await _with_most(setup, entered, most), head.tokens["task.yaml"])},
        confirm=True,
    )
    assert isinstance(saved, task_save.Published), saved
    await checked(setup, entered.task)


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


def _started(acme: Acme) -> int:
    return sum(call.arguments["workflow"] == GRADE_FILE for call in acme.fake.calls_to("start"))


async def _stands(setup: Setup, number: int, **values: Any) -> None:
    """Submission `number`'s latest attempt written as `values`, finished now."""
    latest = max(
        (row for row in await _rows(setup) if row.submission.number == number),
        key=lambda row: row.attempt,
    )
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(
            update(Grading).where(Grading.id == latest.id).values(finished_at=ctx.now, **values)
        )


def _latest(rows: list[Grading], number: int) -> Grading:
    return max(
        (row for row in rows if row.submission.number == number), key=lambda row: row.attempt
    )


async def _lost(setup: Setup, acme: Acme, number: int) -> None:
    """Forgejo gave up on the pipeline of submission `number`'s latest
    attempt, and the sweep found it so."""
    pipeline = _latest(await _rows(setup), number).pipeline_id
    assert pipeline is not None
    acme.fake.ci.end(PipelineId(pipeline), "cancelled")
    await _swept(setup)


async def _swept(setup: Setup) -> None:
    await grading.sweep(setup)
    await setup.settle()


async def _told(setup: Setup, entered: Entered, number: int) -> submissions.Result:
    found = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), number)
    ).grading
    await setup.settle()
    assert found is not None
    return found


class TestItsOwnRetry:
    @pytest.fixture
    def settings(self, migrated_database_url: str) -> Settings:
        return settings_for_tests(
            database_url=migrated_database_url,
            public_url=APP_URL,
            forgejo_public_url=FORGEJO_URL,
            retry_failed=True,
        )

    async def test_with_room_a_failure_is_graded_again(
        self, setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
    ) -> None:
        await _most(setup, acme, entered, 1)
        await _submit(setup, acme, entered, clock, "key-0001-aaaa")

        await _lost(setup, acme, 1)

        retried = _latest(await _rows(setup), 1)
        assert (retried.attempt, retried.status, retried.automatic) == (
            2,
            GradingStatus.QUEUED,
            True,
        )
        # The retry was added with the failure, so its place was never free.
        with pytest.raises(SubmissionLimit):
            await _submit(setup, acme, entered, clock, "key-0002-bbbb")

    async def test_without_room_it_ends_over_the_limit_and_counts_for_nothing(
        self, setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
    ) -> None:
        await _most(setup, acme, entered, 2)
        await _submit(setup, acme, entered, clock, "key-0001-aaaa")
        await _submit(setup, acme, entered, clock, "key-0002-bbbb")
        await _most(setup, acme, entered, 1)

        # The second holds the one place there is now.
        await _lost(setup, acme, 1)
        told = await _told(setup, entered, 1)

        assert (told.status, told.limit, told.runs) == (SubmissionState.OVER_LIMIT, 1, ())
        over = _latest(await _rows(setup), 1)
        assert (over.attempt, over.status, over.automatic, over.submission_limit) == (
            2,
            GradingStatus.OVER_LIMIT,
            True,
            1,
        )
        assert over.pipeline_id is None and over.finished_at is not None
        assert _started(acme) == 2
        # Nothing more is started by sweeping again, and it waits for no one.
        await _swept(setup)
        assert len(await _rows(setup)) == 3
        observer = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)
        assert (await grading.queue_depth(setup, observer, SPRING)).failed == 0
        # The second holds the one place, graded or not.
        with pytest.raises(SubmissionLimit):
            await _submit(setup, acme, entered, clock, "key-0003-cccc")
        await _stands(setup, 2, **GRADED)
        with pytest.raises(SubmissionLimit):
            await _submit(setup, acme, entered, clock, "key-0003-cccc")

    async def test_of_two_failures_that_end_together_one_takes_the_room_there_is(
        self,
        setup: Setup,
        acme: Acme,
        entered: Entered,
        clock: FakeClock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        await _most(setup, acme, entered, 2)
        await _submit(setup, acme, entered, clock, "key-0001-aaaa")
        await _submit(setup, acme, entered, clock, "key-0002-bbbb")
        await _most(setup, acme, entered, 1)
        for row in await _rows(setup):
            acme.fake.ci.end(PipelineId(str(row.pipeline_id)), "cancelled")
        counted, both = 0, asyncio.Event()
        real = submission_limit.over_limit

        async def counting(*given: Any) -> int | None:
            """Each has counted before either is done, where nothing stops it."""
            nonlocal counted
            found = await real(*given)
            counted += 1
            if counted == 2:
                both.set()
            with suppress(TimeoutError):
                await asyncio.wait_for(both.wait(), timeout=1)
            return found

        monkeypatch.setattr("unicon.services.grading.ending.over_limit", counting)
        await _swept(setup)

        latest = [_latest(await _rows(setup), number) for number in (1, 2)]
        assert sorted(row.status for row in latest) == [
            GradingStatus.OVER_LIMIT,
            GradingStatus.QUEUED,
        ]


async def test_a_managers_retry_is_told_beforehand_and_held_to_the_same_rule(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _most(setup, acme, entered, 1)
    await _submit(setup, acme, entered, clock, "key-0001-aaaa")
    await _stands(setup, 1, **FAILED)
    await _submit(setup, acme, entered, clock, "key-0002-bbbb")

    listed = {
        entry.grading.submission_number: entry.grading
        for entry in await grading.list_gradings(setup, manager, entered.task)
    }
    assert (listed[1].retry_limit, listed[2].retry_limit) == (1, None)
    first = listed[1].id

    retried = await grading.retry(setup, manager, first)

    assert (retried.attempt, retried.status, retried.limit, retried.latest) == (
        2,
        GradingStatus.OVER_LIMIT,
        1,
        True,
    )
    assert _started(acme) == 2
    told = await _told(setup, entered, 1)
    assert (told.status, told.limit) == (SubmissionState.OVER_LIMIT, 1)
    # Retried again with no room, it ends over the limit again.
    again = await grading.retry(setup, manager, retried.id)
    assert (again.attempt, again.status) == (3, GradingStatus.OVER_LIMIT)

    # The most raised, there is room, and the list says a retry grades it.
    await _most(setup, acme, entered, 2)
    (latest,) = [
        entry.grading
        for entry in await grading.list_gradings(setup, manager, entered.task)
        if entry.grading.submission_number == 1 and entry.grading.latest
    ]
    assert (latest.status, latest.limit, latest.retry_limit) == (GradingStatus.OVER_LIMIT, 1, None)
    graded = await grading.retry(setup, manager, again.id)
    assert (graded.attempt, graded.status, graded.limit) == (4, GradingStatus.QUEUED, None)


async def test_whether_a_retry_has_room_is_told_without_loading_a_result(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, results_loaded: list[Any]
) -> None:
    await _submit(setup, acme, entered, clock, "key-0001-aaaa")
    await _stands(setup, 1, **GRADED)

    async with setup.unit_of_work() as ctx:
        [row] = await ctx.db.scalars(select(Grading).where(Grading.pipeline == "grading"))
        ctx.db.expunge_all()
        results_loaded.clear()
        over = await submission_limit.over_limit(ctx, row)

    assert over is None
    assert results_loaded and not any(results_loaded)


async def test_the_earliest_delayed_submissions_are_the_ones_graded(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _most(setup, acme, entered, 2)
    await _submit(setup, acme, entered, clock, "key-0001-aaaa")
    await _stands(setup, 1, **GRADED)
    await _submit(setup, acme, entered, clock, "key-0002-bbbb")
    await _stands(setup, 2, **FAILED)
    await _submit(setup, acme, entered, clock, "key-0003-cccc")
    await _stands(setup, 3, **FAILED)
    rows = await _rows(setup)

    # One place is left: the later one, retried first, leaves it to the earlier.
    later = await grading.retry(setup, manager, _latest(rows, 3).id)
    earlier = await grading.retry(setup, manager, _latest(rows, 2).id)

    assert (later.status, earlier.status) == (GradingStatus.OVER_LIMIT, GradingStatus.QUEUED)


async def test_a_save_that_lowers_the_most_regrades_under_the_most_it_saves(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # Two graded and one delayed under a most of 3; a save that changes a
    # test and lowers the most to 2 grades the two again and ends the
    # delayed one over the limit, as its question said.
    await _most(setup, acme, entered, 3)
    for number, key in enumerate(("key-0001-aaaa", "key-0002-bbbb", "key-0003-cccc"), start=1):
        await _submit(setup, acme, entered, clock, key)
        await _stands(setup, number, **(FAILED if number == 3 else GRADED))
    head = await acme.fake.content.list_files(PLATFORM, entered.task)
    edits = {
        "task.yaml": Edit(await _with_most(setup, entered, 2), head.tokens["task.yaml"]),
        "1.ans": Edit(b"4\n", head.tokens["1.ans"]),
    }

    with pytest.raises(ConfirmationRequired) as asked:
        await save_task(setup, acme.ada, entered.task, edits)
    saved = await save_task(setup, acme.ada, entered.task, edits, confirm=True)
    await checked(setup, entered.task)

    assert isinstance(saved, task_save.Published)
    assert asked.value.extra["regrades"] == 2
    over = [
        (row.submission.number, row.status == GradingStatus.OVER_LIMIT)
        for row in await _rows(setup)
        if row.attempt == 2
    ]
    assert over == [(1, False), (2, False), (3, True)]


async def test_a_saves_question_counts_a_run_the_sweep_settled_as_its_regrade_does(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # One place, taken by the first's result; the second's run is lost and
    # the sweep settles it, so it is delayed: the regrade grades the first
    # alone, and the question says so.
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _most(setup, acme, entered, 2)
    await _submit(setup, acme, entered, clock, "key-0001-aaaa")
    await _stands(setup, 1, **GRADED)
    await _submit(setup, acme, entered, clock, "key-0002-bbbb")
    await _most(setup, acme, entered, 1)
    second = _latest(await _rows(setup), 2)
    assert second.pipeline_id is not None
    acme.fake.ci.abandon()
    await _swept(setup)

    async with setup.unit_of_work() as ctx:
        asked, _ = await grading.to_regrade(ctx, entered.task)
    rejudged = await grading.rejudge(setup, manager, entered.task)

    assert (rejudged.queued, rejudged.over_limit) == (1, 1)
    assert asked == rejudged.queued


async def test_a_rejudge_grades_the_earliest_delayed_and_ends_the_rest_over_the_limit(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _most(setup, acme, entered, 2)
    await _submit(setup, acme, entered, clock, "key-0001-aaaa")
    await _stands(setup, 1, **GRADED)
    await _submit(setup, acme, entered, clock, "key-0002-bbbb")
    await _stands(setup, 2, **FAILED)
    await _submit(setup, acme, entered, clock, "key-0003-cccc")
    await _stands(setup, 3, **FAILED)
    async with setup.unit_of_work() as ctx:
        # What a save's confirmation would say runs again: not the third.
        assert await grading.to_regrade(ctx, entered.task) == (2, 0)
        assert await grading.to_regrade(ctx, entered.task, limit=3) == (3, 0)

    rejudged = await grading.rejudge(setup, manager, entered.task)
    await setup.settle()

    assert (rejudged.queued, rejudged.over_limit) == (2, 1)
    rows = await _rows(setup)
    assert [(row.submission.number, row.attempt, row.status) for row in rows] == [
        (1, 1, GradingStatus.DONE),
        (1, 2, GradingStatus.DISPATCHED),
        (2, 1, GradingStatus.SYSTEM_ERROR),
        (2, 2, GradingStatus.DISPATCHED),
        (3, 1, GradingStatus.SYSTEM_ERROR),
        (3, 2, GradingStatus.OVER_LIMIT),
    ]
    # Again: the one over the limit, still without room, is left as it is.
    again = await grading.rejudge(setup, manager, entered.task)
    assert (again.queued, again.left_running, again.over_limit) == (0, 2, 0)
    assert len(await _rows(setup)) == 6

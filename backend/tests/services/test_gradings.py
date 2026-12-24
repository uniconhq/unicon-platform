"""A grading from its queued row to its result, over a real Postgres and the
fake: its start, the sweep, and the organiser's cancel, retry and rejudge.
"""

import uuid
from collections.abc import Callable, Coroutine
from datetime import timedelta
from fractions import Fraction
from typing import Any

import pytest
from sqlalchemy import delete, select, update

from tests.conftest import offer_only
from tests.services.conftest import (
    Acme,
    Entered,
    checked,
    organiser,
    publish,
    reached,
    released,
    upload,
    write_contest,
)
from unicon.adapters.ci.fake import Token
from unicon.db.tables import Grading
from unicon.db.tables import Submission as SubmissionRow
from unicon.db.tables import Upload as UploadRow
from unicon.domain.content import Edit
from unicon.domain.environment.tools import languages
from unicon.domain.errors import (
    Conflict,
    Forbidden,
    InvalidReason,
    NotFound,
    SubmissionLimit,
    WrongStatus,
)
from unicon.domain.grading import (
    CANCEL_REASON_MAX,
    GRADE_FILE,
    NEVER_BEGAN,
    START_WAIT,
    GradingStatus,
)
from unicon.domain.identity import PLATFORM, User
from unicon.domain.ids import PipelineId, TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.run_task.show_rules import canonical, run_id_of
from unicon.domain.submission_state import SubmissionState
from unicon.domain.submissions import SubmittedInput
from unicon.domain.yaml_models import load_mapping
from unicon.runtime.setup import Setup
from unicon.services import grading, submissions
from unicon.services.access import Organiser
from unicon.services.grading.records import NO_RUN
from unicon.services.grading.rows import find
from unicon.services.submissions.recovering import reconcile
from unicon.testing import FakeClock, head_request, request_text, save_task

KEY = "key-0001-aaaa"
SOURCE = b"print(sum(map(int, input().split())))\n"
SUM = Scope("acme", "spring", "sum")
SUM_RUN = run_id_of(canonical({"input": "1.in", "answer": "1.ans"}))
"""The id of sum's one run."""
RESULT = {
    "schema_version": 6,
    "runs": [
        {
            "id": SUM_RUN,
            "key": {"input": "1.in", "answer": "1.ans"},
            "reports": {"score": 1},
            "texts": {},
        }
    ],
}
"""The result of sum's one run, right."""


async def _submit(setup: Setup, acme: Acme, entered: Entered, key: str = KEY) -> Grading:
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
    return (await _rows(setup))[-1]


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


async def _row(setup: Setup, row: uuid.UUID) -> Grading:
    async with setup.unit_of_work() as ctx:
        found = await find(ctx, row)
        assert found is not None
        return found


async def _set(setup: Setup, grading: uuid.UUID, **values: Any) -> None:
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(update(Grading).where(Grading.id == grading).values(**values))


async def _graded(setup: Setup, grading: uuid.UUID) -> None:
    await _set(setup, grading, status=GradingStatus.DONE, result=RESULT, error=None)


Start = Callable[[Setup, Grading], Coroutine[Any, Any, None]]


@pytest.fixture
def unstarted(monkeypatch: pytest.MonkeyPatch) -> Start:
    """Gradings left `queued` when the submit commits, for a test of what the
    CI asks while a start is under way, and the start itself, run when the
    test says.
    """
    real = grading.starting.start

    async def later(ctx: Any, grading: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(grading.starting, "start", later)

    async def start(setup: Setup, row: Grading) -> None:
        async with setup.unit_of_work() as ctx:
            await real(ctx, row.id)

    return start


async def _listed(
    setup: Setup, organiser: Organiser, task: TaskId, *, limit: int = 100
) -> list[grading.GradingRecord]:
    """The task's gradings as `grading.list` gives them, without who
    submitted each.
    """
    return [
        entry.grading for entry in await grading.list_gradings(setup, organiser, task, limit=limit)
    ]


def _held(acme: Acme, scope: Scope, role: Role) -> Organiser:
    """Someone checked as holding `role` at `scope` and nothing else."""
    return Organiser(
        user=User(id=9, username="eve"),
        grants=(RoleGrant(scope, role),),
        scope=scope,
        role=role,
        identity=acme.ada.identity,
    )


async def test_a_submit_starts_one_run_as_the_platform_on_a_machine_its_size(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    row = await _submit(setup, acme, entered)

    after = await _row(setup, row.id)
    assert after.status == GradingStatus.DISPATCHED
    assert after.pipeline_id is not None
    assert after.dispatched_at == clock.now()
    [started] = acme.fake.calls_to("start")
    assert started.identity == PLATFORM
    [publication] = await acme.fake.workspaces.list_publications(entered.task)
    assert started.arguments == {
        "grading": row.id,
        "publication": publication.id,
        "workflow": GRADE_FILE,
        "runs_on": ("mem-1gb", "cores-1", "ours"),
    }
    run = acme.fake.ci.pipelines[PipelineId(after.pipeline_id)]
    assert run.dispatch.submission_version == row.submission.version
    # Each exec step reserves what Python's compile box or its 256 MB run
    # needs, with the program it copies in.
    assert run.run.memory == {"solution": 512 + 32, "compare": 512 + 32}


async def test_a_start_forgejo_refuses_is_a_system_error_saying_why_and_a_retry_starts_again(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.ci.refuse_starts = 1
    row = await _submit(setup, acme, entered)

    assert (row.status, row.error, row.pipeline_id) == (
        GradingStatus.SYSTEM_ERROR,
        NO_RUN,
        None,
    )
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    retried = await grading.retry(setup, manager, row.id)
    await setup.settle()
    assert (await _row(setup, retried.id)).status == GradingStatus.DISPATCHED


async def test_the_token_of_a_grading_whose_start_failed_goes_with_the_next_sweep(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.ci.refuse_starts = 1
    row = await _submit(setup, acme, entered)
    assert row.status == GradingStatus.SYSTEM_ERROR
    assert set(acme.fake.ci.tokens) == {row.id}

    await grading.sweep(setup)

    assert acme.fake.ci.tokens == {}


REASON = "The checker crashed on this one; it is not counted."


async def test_managers_cancel_only_a_grading_in_system_error_and_say_why(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    with pytest.raises(WrongStatus) as waiting:
        await grading.cancel(setup, manager, row.id, REASON)
    assert waiting.value.extra == {"current": "dispatched"}
    assert waiting.value.detail.endswith("and this one is starting.")
    for unsaid in ("", "   ", "x" * (CANCEL_REASON_MAX + 1)):
        with pytest.raises(InvalidReason):
            await grading.cancel(setup, manager, row.id, unsaid)
    acme.fake.ci.abandon()
    await grading.sweep(setup)

    cancelled = await grading.cancel(setup, manager, row.id, f"  {REASON}\n")

    assert (cancelled.status, cancelled.error, cancelled.cancel_reason) == (
        GradingStatus.CANCELLED,
        NEVER_BEGAN,
        REASON,
    )
    with pytest.raises(WrongStatus) as refused:
        await grading.cancel(setup, manager, row.id, REASON)
    assert refused.value.extra == {"current": "cancelled"}
    (listed,) = await _listed(setup, manager, entered.task)
    assert (listed.status, listed.cancel_reason) == (GradingStatus.CANCELLED, REASON)


async def test_a_cancelled_submission_reads_as_cancelled_and_frees_its_place_under_the_max(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _set(setup, row.id, status=GradingStatus.SYSTEM_ERROR, error="The checker crashed.")
    before = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert before is not None
    assert (before.status, before.reason) == (SubmissionState.DELAYED, None)

    await grading.cancel(setup, manager, row.id, REASON)

    after = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert after is not None
    assert (after.status, after.reason) == (SubmissionState.CANCELLED, REASON)
    assert (await _row(setup, row.id)).error == "The checker crashed."
    # A task that takes one submission takes another once that one is cancelled.
    await _limit_to_one(setup, acme, entered)
    clock.advance(timedelta(seconds=31))
    second = await _submit(setup, acme, entered, key="key-0002-bbbb")
    assert second.submission.number == 2
    clock.advance(timedelta(seconds=31))
    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, entered, key="key-0003-cccc")
    # A rejudge leaves the cancelled one as it is.
    rejudged = await grading.rejudge(setup, manager, entered.task)
    assert (rejudged.queued, rejudged.cancelled, rejudged.left_running) == (0, 0, 1)
    # So does a retry: the cancel ended the submission, and it stays out of the max.
    with pytest.raises(WrongStatus) as refused:
        await grading.retry(setup, manager, row.id)
    assert "cancelled" in refused.value.detail
    assert refused.value.extra == {"current": "cancelled"}
    first = [found for found in await _rows(setup) if found.submission.number == 1]
    assert [(found.attempt, found.status) for found in first] == [(1, GradingStatus.CANCELLED)]


async def _limit_to_one(setup: Setup, acme: Acme, entered: Entered) -> None:
    request = load_mapping("task.yaml", await head_request(setup, entered.task))
    request["submissions"] = {"max": 1}
    head = await acme.fake.content.list_files(PLATFORM, entered.task)
    await save_task(
        setup,
        acme.ada,
        entered.task,
        {"task.yaml": Edit(request_text(request), head.tokens["task.yaml"])},
        confirm=True,
    )
    await checked(setup, entered.task)


async def test_only_the_latest_attempt_of_a_submission_is_cancelled(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _set(setup, row.id, status=GradingStatus.SYSTEM_ERROR, error="The checker crashed.")
    retried = await grading.retry(setup, manager, row.id)
    await _set(setup, retried.id, status=GradingStatus.SYSTEM_ERROR, error="Again.")

    with pytest.raises(Conflict):
        await grading.cancel(setup, manager, row.id, REASON)
    cancelled = await grading.cancel(setup, manager, retried.id, REASON)

    assert (cancelled.attempt, cancelled.status) == (2, GradingStatus.CANCELLED)


async def test_only_the_latest_attempt_of_a_submission_is_retried(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _set(setup, row.id, status=GradingStatus.SYSTEM_ERROR, error="The checker crashed.")
    retried = await grading.retry(setup, manager, row.id)
    await _set(setup, retried.id, status=GradingStatus.DONE, error=None)

    # The earlier attempt graded against what the later one replaced.
    with pytest.raises(Conflict) as refused:
        await grading.retry(setup, manager, row.id)
    assert "later attempt" in refused.value.detail
    again = await grading.retry(setup, manager, retried.id)

    assert (again.attempt, again.latest) == (3, True)
    assert [found.attempt for found in await _rows(setup)] == [1, 2, 3]
    listed = await _listed(setup, manager, entered.task, limit=2)
    assert [(found.attempt, found.latest) for found in listed] == [(3, True), (2, False)]


async def _broken_after_a_result(
    setup: Setup, acme: Acme, entered: Entered, manager: Organiser
) -> tuple[Grading, uuid.UUID]:
    """Submission 1 graded with a result, and its retry ended in a system
    error: the first attempt and the second's id.
    """
    row = await _submit(setup, acme, entered)
    await _graded(setup, row.id)
    retried = await grading.retry(setup, manager, row.id)
    await _set(setup, retried.id, status=GradingStatus.SYSTEM_ERROR, error="The checker crashed.")
    return row, retried.id


async def test_a_failed_regrade_leaves_the_submission_at_its_last_result(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _broken_after_a_result(setup, acme, entered, manager)

    listed = {found.attempt: found for found in await _listed(setup, manager, entered.task)}
    told = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading

    assert (listed[2].latest, listed[2].status, listed[2].last_good) == (
        True,
        GradingStatus.SYSTEM_ERROR,
        1,
    )
    assert (listed[1].latest, listed[1].last_good) == (False, None)
    assert told is not None and (told.attempt, told.status) == (1, SubmissionState.GRADED)
    assert [(run["group"], run["reports"]) for run in told.runs] == [
        ("all", [{"title": "score", "unit": None, "number": 1}])
    ]
    assert [(value.name, value.number) for value in told.run_values] == [("score", Fraction(1))]
    seen = await submissions.organised(
        setup, manager, entered.task, ContestantOwner(entered.contestant), 1
    )
    assert seen.grading is not None and (seen.grading.attempt, seen.grading.status) == (
        1,
        GradingStatus.DONE,
    )


async def test_a_submission_with_no_result_whose_grading_failed_is_delayed_and_nothing_more(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    row = await _submit(setup, acme, entered)
    await _set(setup, row.id, status=GradingStatus.SYSTEM_ERROR, error="The checker crashed.")

    told = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    (listed,) = await _listed(setup, manager, entered.task)

    assert told is not None
    assert (told.attempt, told.status, told.reason, told.runs) == (
        1,
        SubmissionState.DELAYED,
        None,
        (),
    )
    assert (listed.status, listed.error, listed.last_good) == (
        GradingStatus.SYSTEM_ERROR,
        "The checker crashed.",
        None,
    )


async def test_a_cancel_after_a_result_keeps_the_result_and_its_place_under_the_max(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    _, broken = await _broken_after_a_result(setup, acme, entered, manager)

    cancelled = await grading.cancel(setup, manager, broken, REASON)

    assert (cancelled.status, cancelled.last_good) == (GradingStatus.CANCELLED, 1)
    shown = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert shown is not None and (shown.attempt, shown.status) == (1, SubmissionState.GRADED)
    # A cancel stays final for grading: a rejudge passes the submission over.
    rejudged = await grading.rejudge(setup, manager, entered.task)
    assert rejudged.queued == 0
    assert [found.attempt for found in await _rows(setup)] == [1, 2]
    # The submission still stands at its result, so it still takes its place under the max.
    await _limit_to_one(setup, acme, entered)
    clock.advance(timedelta(seconds=31))
    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, entered, key="key-0002-bbbb")


async def test_a_managers_retry_after_a_failed_one_keeps_the_last_result_meanwhile(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    _, broken = await _broken_after_a_result(setup, acme, entered, manager)

    retried = await grading.retry(setup, manager, broken)
    assert (retried.attempt, retried.last_good, retried.automatic) == (3, 1, False)
    await _set(setup, retried.id, status=GradingStatus.SYSTEM_ERROR, error="Again.")

    listed = {found.attempt: found for found in await _listed(setup, manager, entered.task)}
    assert (listed[3].latest, listed[3].last_good) == (True, 1)
    assert (listed[2].latest, listed[2].last_good) == (False, None)
    told = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert told is not None and (told.attempt, told.status) == (1, SubmissionState.GRADED)


async def test_a_lost_regrade_settled_by_the_sweep_leaves_the_last_result(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    row = await _submit(setup, acme, entered)
    await _graded(setup, row.id)
    retried = await grading.retry(setup, manager, row.id)
    await setup.settle()
    acme.fake.ci.abandon()

    await grading.sweep(setup)

    told = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert told is not None and (told.attempt, told.status) == (1, SubmissionState.GRADED)
    (latest,) = [found for found in await _listed(setup, manager, entered.task) if found.latest]
    assert (latest.status, latest.error, latest.last_good) == (
        GradingStatus.SYSTEM_ERROR,
        NEVER_BEGAN,
        1,
    )
    again = await grading.retry(setup, manager, retried.id)
    assert again.attempt == 3


async def test_a_broken_attempt_keeps_its_last_result_whatever_the_contests_settings(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await _broken_after_a_result(setup, acme, entered, manager)
    await write_contest(acme.fake, "tasks: [\n")

    (listed,) = [found for found in await _listed(setup, manager, entered.task) if found.latest]

    assert (listed.status, listed.last_good) == (GradingStatus.SYSTEM_ERROR, 1)


async def test_a_grading_is_no_such_grading_to_an_organiser_who_does_not_observe_its_task(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    row = await _submit(setup, acme, entered)
    stranger = _held(acme, Scope("other"), Role.ADMIN)
    observer = _held(acme, SUM, Role.OBSERVER)

    assert await grading.task_of(setup, row.id) == entered.task
    with pytest.raises(NotFound):
        await grading.task_of(setup, uuid.uuid4())
    with pytest.raises(NotFound):
        await grading.cancel(setup, stranger, row.id, REASON)
    with pytest.raises(NotFound):
        await grading.cancel(setup, acme.ada, uuid.uuid4(), REASON)
    with pytest.raises(Forbidden):
        await grading.cancel(setup, observer, row.id, REASON)
    assert [found.id for found in await _listed(setup, observer, entered.task)] == [row.id]


async def test_a_retry_makes_a_new_attempt_and_keeps_the_old(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    with pytest.raises(WrongStatus) as unfinished:
        await grading.retry(setup, manager, row.id)
    assert unfinished.value.detail.startswith("This grading is starting and has not finished")
    await _graded(setup, row.id)

    retried = await grading.retry(setup, manager, row.id)

    assert (retried.attempt, retried.status, retried.publication) == (
        2,
        GradingStatus.QUEUED,
        row.publication_id,
    )
    await setup.settle()
    assert (await _row(setup, retried.id)).status == GradingStatus.DISPATCHED
    old, new = await _rows(setup)
    assert (old.id, old.status, old.result) == (row.id, GradingStatus.DONE, RESULT)
    assert (new.id, new.submission_id) == (retried.id, old.submission_id)
    with pytest.raises(Conflict):
        await grading.retry(setup, manager, row.id)
    # While the new attempt is graded, the submission is read by the result it has.
    result = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert result is not None
    assert (result.attempt, result.status) == (1, SubmissionState.GRADED)


async def test_a_rejudge_grades_every_submission_again_against_the_current_publication(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    first = await _submit(setup, acme, entered)
    await _graded(setup, first.id)
    clock.advance(timedelta(seconds=31))
    second = await _submit(setup, acme, entered, key="key-0002-bbbb")
    republished = await publish(setup, acme, entered.task, statement=b"Add the two numbers.\n")
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)

    rejudged = await grading.rejudge(setup, manager, entered.task)
    await setup.settle()

    assert (rejudged.publication, rejudged.queued, rejudged.cancelled) == (
        republished.publication,
        2,
        1,
    )
    rows = await _rows(setup)
    assert [(row.submission.number, row.attempt, row.status) for row in rows] == [
        (1, 1, GradingStatus.DONE),
        (1, 2, GradingStatus.DISPATCHED),
        (2, 1, GradingStatus.CANCELLED),
        (2, 2, GradingStatus.DISPATCHED),
    ]
    assert {row.publication_id for row in rows if row.attempt == 2} == {republished.publication}
    # Each new attempt starts a run of its own.
    assert {row.pipeline_id for row in rows if row.attempt == 2}.isdisjoint(
        {rows[0].pipeline_id, rows[2].pipeline_id}
    )
    assert rows[0].result == RESULT
    again = await grading.rejudge(setup, manager, entered.task)
    assert (again.queued, again.left_running) == (0, 2)
    with pytest.raises(Forbidden):
        await grading.rejudge(setup, _held(acme, SUM, Role.OBSERVER), entered.task)
    assert second.submission.number == 2


async def test_a_task_of_a_version_exec_no_longer_offers_goes_on_until_its_next_save(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = languages()["python"].versions[0]
    asked = f"environment: {{python: {{version: '{version}'}}}}\n".encode()
    await publish(setup, acme, entered.task, asked)
    offer_only(monkeypatch, "python", "99")

    assert (await reached(setup, entered.session, entered.task)).published.name == "sum"
    row = await _submit(setup, acme, entered)
    assert row.status == GradingStatus.DISPATCHED
    await _graded(setup, row.id)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    assert (await grading.rejudge(setup, manager, entered.task)).queued == 1
    await setup.settle()
    assert [row.status for row in await _rows(setup)] == ["done", "dispatched"]
    with pytest.raises(AssertionError, match="Python offers 99"):
        await publish(setup, acme, entered.task, statement=b"Add the two numbers.\n")


async def test_the_reconcile_stores_a_submission_that_is_not_stored_and_starts_its_grading(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    row = await _submit(setup, acme, entered)
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(delete(Grading).where(Grading.pipeline != "save"))
        await ctx.db.execute(update(UploadRow).values(submission_id=None))
        await ctx.db.execute(delete(SubmissionRow))
    clock.advance(timedelta(days=3))

    async with setup.unit_of_work() as ctx:
        done = await reconcile(ctx)

    assert (done.contests, done.submissions, done.inserted) == (1, 1, 1)
    await setup.settle()
    [made] = await _rows(setup)
    assert (made.submission_id, made.submission.idempotency_key, made.status, made.attempt) == (
        row.submission_id,
        KEY,
        GradingStatus.DISPATCHED,
        1,
    )
    async with setup.unit_of_work() as ctx:
        again = await reconcile(ctx)
    assert again.inserted == 0
    assert len(await _rows(setup)) == 1


async def test_a_grading_whose_start_was_lost_is_started_by_the_sweep_and_once(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, unstarted: Start
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    clock.advance(START_WAIT)

    (waiting,) = await _listed(setup, manager, entered.task)
    await grading.sweep(setup)
    (late,) = await _listed(setup, manager, entered.task)
    await unstarted(setup, row)

    assert waiting.status == GradingStatus.QUEUED
    assert (late.status, late.error) == (GradingStatus.DISPATCHED, None)
    assert len(acme.fake.calls_to("start")) == 1


async def test_a_first_start_drops_no_token(setup: Setup, acme: Acme, entered: Entered) -> None:
    row = await _submit(setup, acme, entered)

    after = await _row(setup, row.id)
    assert after.status == GradingStatus.DISPATCHED
    assert acme.fake.calls_to("drop_token") == []


async def test_a_start_after_one_that_died_with_its_token_made_makes_another(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, unstarted: Start
) -> None:
    # Forgejo refuses a second token of a name it holds.
    row = await _submit(setup, acme, entered)
    acme.fake.ci.tokens[row.id] = Token("left by the start that died", "acme/old")
    clock.advance(START_WAIT)

    await unstarted(setup, row)

    after = await _row(setup, row.id)
    assert (after.status, after.error) == (GradingStatus.DISPATCHED, None)
    assert acme.fake.ci.tokens[row.id].value != "left by the start that died"


async def test_a_run_no_machine_took_is_settled_by_the_sweep_not_by_a_read(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    row = await _submit(setup, acme, entered)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    acme.fake.ci.abandon()

    (read,) = await _listed(setup, manager, entered.task)
    await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    assert acme.fake.calls_to("pipeline_state") == []
    await grading.sweep(setup)

    assert (read.status, read.error) == (GradingStatus.DISPATCHED, None)
    after = await _row(setup, row.id)
    assert (after.status, after.error) == (GradingStatus.SYSTEM_ERROR, NEVER_BEGAN)
    told = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert told is not None and told.status == SubmissionState.DELAYED


async def test_a_run_still_waiting_in_the_queue_is_left_alone_however_long(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    row = await _submit(setup, acme, entered)
    clock.advance(timedelta(hours=30))

    await grading.sweep(setup)

    result = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert result is not None and result.status == SubmissionState.GRADING
    after = await _row(setup, row.id)
    assert (after.status, after.error) == (GradingStatus.DISPATCHED, None)


async def test_the_sweep_asks_the_ci_once_a_row_about_its_one_run(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    first = await _submit(setup, acme, entered)
    clock.advance(timedelta(seconds=31))
    second = await _submit(setup, acme, entered, key="key-0002-bbbb")

    await grading.sweep(setup)

    asked = [each.arguments["pipeline"] for each in acme.fake.calls_to("pipeline_state")]
    assert sorted(asked) == sorted([str(first.pipeline_id), str(second.pipeline_id)])


async def test_a_ci_that_does_not_say_where_a_run_is_loses_nothing(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    row = await _submit(setup, acme, entered)
    acme.fake.ci.abandon()
    acme.fake.unavailable = True

    await grading.sweep(setup)

    acme.fake.unavailable = False
    assert (await _row(setup, row.id)).status == GradingStatus.DISPATCHED
    result = (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
    ).grading
    assert result is not None and result.status == SubmissionState.GRADING


async def test_a_run_cancelled_before_its_steps_began_is_settled_and_retried_by_a_manager(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    row = await _submit(setup, acme, entered)
    acme.fake.ci.end(PipelineId(str((await _row(setup, row.id)).pipeline_id)), "cancelled")
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)

    await grading.sweep(setup)
    (listed,) = await _listed(setup, manager, entered.task)
    retried = await grading.retry(setup, manager, row.id)

    assert (listed.status, listed.error) == (GradingStatus.SYSTEM_ERROR, NEVER_BEGAN)
    await setup.settle()
    _, new = await _rows(setup)
    assert (new.id, new.status) == (retried.id, GradingStatus.DISPATCHED)

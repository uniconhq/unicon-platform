"""After a regrade of many, the organisers see what it changed: each
submission's latest attempt compared with the result that counted when the
regrade began.
"""

import asyncio
import uuid
from datetime import timedelta
from fractions import Fraction
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.services.conftest import SPRING, Acme, Entered, checked, organiser, reached, upload
from unicon.db.tables import Grading, Regrade
from unicon.db.tables import Submission as SubmissionRow
from unicon.domain.content import Edit
from unicon.domain.errors import Forbidden, NotFound
from unicon.domain.identity import PLATFORM, User
from unicon.domain.ids import PublicationId, TaskId
from unicon.domain.regrades import ChangeKind, RegradeCause, ValueChange
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.run_task.show_rules import canonical, run_id_of
from unicon.domain.submissions import SubmittedInput
from unicon.domain.yaml_models import load_mapping
from unicon.runtime.setup import Setup
from unicon.services import grading, submissions
from unicon.services.access import Organiser
from unicon.services.results import regrades
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import Published
from unicon.testing import FakeClock, head_request, request_text, save_task

SOURCE = b"print(sum(map(int, input().split())))\n"
SUM = Scope("acme", "spring", "sum")
SUM_RUN = run_id_of(canonical({"input": "1.in", "answer": "1.ans"}))
"""The id of sum's one run."""


def _result(score: int) -> dict[str, Any]:
    return {
        "schema_version": 6,
        "runs": [
            {
                "id": SUM_RUN,
                "key": {"input": "1.in", "answer": "1.ans"},
                "reports": {"score": score},
                "texts": {},
            }
        ],
    }


RIGHT: dict[str, Any] = {"status": "done", "result": _result(1)}
WRONG: dict[str, Any] = {"status": "done", "result": _result(0)}
FAILED: dict[str, Any] = {"status": "system_error", "error": "The checker crashed."}


async def _submit(setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, n: int) -> None:
    clock.advance(timedelta(seconds=31))
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        {
            "code": SubmittedInput(uploads=(made.id,)),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key=f"key-000{n}-aaaa",
    )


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


async def _stands(setup: Setup, number: int, **values: Any) -> None:
    """Submission `number`'s latest attempt written as `values`."""
    latest = max(
        (row for row in await _rows(setup) if row.submission.number == number),
        key=lambda row: row.attempt,
    )
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(update(Grading).where(Grading.id == latest.id).values(**values))


async def _five(setup: Setup, acme: Acme, entered: Entered, clock: FakeClock) -> None:
    """Five submissions: four graded, right, wrong, right, right, and the
    fifth delayed.
    """
    for number, stands in enumerate((RIGHT, WRONG, RIGHT, RIGHT, FAILED), start=1):
        await _submit(setup, acme, entered, clock, number)
        await _stands(setup, number, **stands)


def _held(acme: Acme, scope: Scope, role: Role) -> Organiser:
    """Someone checked as holding `role` at `scope` and nothing else."""
    return Organiser(
        user=User(id=9, username="eve"),
        grants=(RoleGrant(scope, role),),
        scope=scope,
        role=role,
        identity=acme.ada.identity,
    )


def _counts(summary: regrades.Summary) -> dict[ChangeKind, int]:
    return {change: count for change, count in summary.counts.items() if count}


async def test_a_regrade_and_its_cost_load_no_full_result_which_together_may_be_gigabytes(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, results_loaded: list[Any]
) -> None:
    await _five(setup, acme, entered, clock)
    another = PublicationId("another")
    results_loaded.clear()

    async with setup.unit_of_work() as ctx:
        cost = await grading.to_regrade(ctx, entered.task, limit=5)
        behind = await grading.behind(ctx, entered.task, another)
        made = await grading.regrade(
            ctx, entered.task, another, cause=RegradeCause.REJUDGE, by=7, limit=5
        )

    assert (cost, behind, made.queued) == ((5, 0), True, 5)
    assert len(results_loaded) >= 15 and not any(results_loaded)


@pytest.mark.parametrize("scores", [False, True])
async def test_a_regrades_summary_loads_no_result(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    clock: FakeClock,
    results_loaded: list[Any],
    scores: bool,
) -> None:
    await _five(setup, acme, entered, clock)
    live = (await _rows(setup))[0].publication_id
    async with setup.unit_of_work() as ctx:
        made = await grading.regrade(
            ctx, entered.task, live, cause=RegradeCause.REJUDGE, by=7, limit=5, scores=scores
        )
    assert made.regrade is not None
    await setup.settle()
    if scores:
        async with setup.unit_of_work() as ctx:
            await ctx.db.execute(update(Grading).where(Grading.pipeline == "score").values(**RIGHT))
    else:
        for number in range(1, 5):
            await _stands(setup, number, **RIGHT)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    results_loaded.clear()

    (summary,) = await regrades.latest(setup, manager, SPRING)

    assert (summary.total, summary.graded, summary.running) == (5, 4, True)
    assert results_loaded and not any(results_loaded)
    # The list of its gradings still gives each one's result.
    listed = await regrades.gradings_of(setup, manager, SPRING, made.regrade)
    assert [entry.grading.result is not None for entry in listed] == [False, True, True, True, True]


async def test_a_rejudge_is_one_regrade_and_says_what_it_changed(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _five(setup, acme, entered, clock)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    observer = _held(acme, Scope("acme", "spring"), Role.OBSERVER)

    rejudged = await grading.rejudge(setup, manager, entered.task)

    assert rejudged.queued == 5 and rejudged.regrade is not None
    async with setup.unit_of_work() as ctx:
        kept = await ctx.db.get(Regrade, rejudged.regrade)
    assert kept is not None
    assert (kept.task_id, kept.cause, kept.started_by, kept.publication_id) == (
        entered.task,
        RegradeCause.REJUDGE,
        7,
        rejudged.publication,
    )
    assert {row.regrade_id for row in await _rows(setup) if row.attempt == 2} == {kept.id}
    assert {row.regrade_id for row in await _rows(setup) if row.attempt == 1} == {None}
    # Four graded again, whatever their scores now, and one still running.
    for number, stands in ((1, WRONG), (2, RIGHT), (3, WRONG), (4, RIGHT)):
        await _stands(setup, number, **stands)

    (summary,) = await regrades.latest(setup, observer, SPRING)

    assert (summary.id, summary.task, summary.label, summary.cause) == (
        kept.id,
        entered.task,
        "A",
        RegradeCause.REJUDGE,
    )
    assert (summary.started_by, summary.started_by_name) == (7, "ada")
    assert (summary.total, summary.graded, summary.running) == (5, 4, True)
    assert _counts(summary) == {ChangeKind.REGRADED: 4, ChangeKind.RUNNING: 1}

    graded = await regrades.gradings_of(
        setup, observer, SPRING, kept.id, change=ChangeKind.REGRADED
    )
    first = next(entry for entry in graded if entry.grading.submission_number == 1)
    change = first.grading.change
    assert change is not None and change.earlier is not None and change.now is not None
    assert (first.grading.attempt, first.label) == (2, "A")
    assert (change.change, change.earlier, change.now) == (
        ChangeKind.REGRADED,
        1,
        2,
    )
    assert sorted(entry.grading.submission_number for entry in graded) == [1, 2, 3, 4]
    every = await regrades.gradings_of(setup, observer, SPRING, kept.id)
    assert [entry.grading.submission_number for entry in every] == [5, 4, 3, 2, 1]
    assert all(entry.grading.regrade == kept.id for entry in every)

    # The delayed one graded, it is newly graded: there was nothing to compare.
    await _stands(setup, 5, **RIGHT)
    (summary,) = await regrades.latest(setup, observer, SPRING)
    assert (summary.graded, summary.running, summary.counts[ChangeKind.NEW]) == (5, False, 1)


async def test_a_rejudge_answers_before_its_runs_start(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A rejudge of thousands answers at once; its runs start behind it.
    await _five(setup, acme, entered, clock)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    opened = asyncio.Event()
    start = acme.fake.ci.grading.start

    async def held(*given: Any) -> Any:
        await opened.wait()
        return await start(*given)

    monkeypatch.setattr(acme.fake.ci.grading, "start", held)

    rejudged = await asyncio.wait_for(grading.rejudge(setup, manager, entered.task), 5)

    assert rejudged.queued == 5
    assert {row.status for row in await _rows(setup) if row.attempt == 2} == {"queued"}
    opened.set()
    await setup.settle()
    assert {row.status for row in await _rows(setup) if row.attempt == 2} == {"dispatched"}


async def test_a_retry_of_a_regrades_attempt_belongs_to_it(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered, clock, 1)
    await _stands(setup, 1, **RIGHT)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    rejudged = await grading.rejudge(setup, manager, entered.task)
    await _stands(setup, 1, **FAILED)
    (failed,) = [row for row in await _rows(setup) if row.attempt == 2]
    (summary,) = await regrades.latest(setup, manager, SPRING)
    assert _counts(summary) == {ChangeKind.FAILED: 1}

    retried = await grading.retry(setup, manager, failed.id)

    assert retried.regrade == rejudged.regrade
    (summary,) = await regrades.latest(setup, manager, SPRING)
    assert _counts(summary) == {ChangeKind.RUNNING: 1}
    await _stands(setup, 1, **WRONG)
    (summary,) = await regrades.latest(setup, manager, SPRING)
    assert _counts(summary) == {ChangeKind.REGRADED: 1}
    # Retried again, it is still the regrade's; a retry of an attempt of no
    # regrade belongs to none.
    again = await grading.retry(setup, manager, retried.id)
    assert again.regrade == rejudged.regrade
    await _submit(setup, acme, entered, clock, 2)
    (second,) = [row for row in await _rows(setup) if row.submission.number == 2]
    await _stands(setup, 2, **RIGHT)
    assert (await grading.retry(setup, manager, second.id)).regrade is None


async def test_a_saves_regrade_is_one_too_and_replaces_the_one_before(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered, clock, 1)
    await _stands(setup, 1, **RIGHT)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    await grading.rejudge(setup, manager, entered.task)
    await _stands(setup, 1, **RIGHT)

    head = await acme.fake.content.list_files(PLATFORM, entered.task)
    request = await _request(setup, entered.task)
    request["runs"].append({"input": "tests/2.in", "answer": "tests/2.ans"})
    saved = await save_task(
        setup,
        acme.ada,
        entered.task,
        {
            "task.yaml": Edit(request_text(request), head.tokens["task.yaml"]),
            "tests/2.in": Edit(b"2 2\n", None),
            "tests/2.ans": Edit(b"4\n", None),
        },
        confirm=True,
    )
    await checked(setup, entered.task)

    assert isinstance(saved, task_save.Published)
    (summary,) = await regrades.latest(setup, manager, SPRING)
    assert (summary.cause, summary.publication, summary.started_by) == (
        RegradeCause.SAVE,
        saved.publication,
        7,
    )
    assert _counts(summary) == {ChangeKind.RUNNING: 1}


async def _request(setup: Setup, task: TaskId) -> dict[str, Any]:
    return load_mapping("task.yaml", await head_request(setup, task))


async def _save(setup: Setup, acme: Acme, task: TaskId, files: dict[str, bytes]) -> Published:
    """ada's save of the task's `files` over what they hold, confirmed."""
    head = await acme.fake.content.list_files(PLATFORM, task)
    saved = await save_task(
        setup,
        acme.ada,
        task,
        {path: Edit(content, head.tokens[path]) for path, content in files.items()},
        confirm=True,
    )
    assert isinstance(saved, Published), saved
    await checked(setup, task)
    return saved


async def test_each_side_of_a_saves_regrade_is_an_attempt_and_its_values_are_compared(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # A save that breaks the test's answer regrades bob's result: graded
    # again either way, its score told as changed once the run is wrong.
    await _submit(setup, acme, entered, clock, 1)
    await _stands(setup, 1, **RIGHT)
    await _save(setup, acme, entered.task, {"1.ans": b"4\n"})
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)

    await _stands(setup, 1, **RIGHT)
    (summary,) = await regrades.latest(setup, manager, SPRING)
    (entry,) = await regrades.gradings_of(setup, manager, SPRING, summary.id)

    change = entry.grading.change
    assert change is not None and change.earlier is not None and change.now is not None
    assert (change.earlier, change.now) == (1, 2)
    assert _counts(summary) == {ChangeKind.REGRADED: 1}
    assert (await regrades.run_summary(setup, manager, entered.task, summary.id)).changed == ()
    await _stands(setup, 1, **WRONG)
    (changed,) = (await regrades.run_summary(setup, manager, entered.task, summary.id)).changed
    assert changed.values == (ValueChange("score", Fraction(1), Fraction(0)),)


async def test_a_finished_regrade_reads_the_same_after_a_later_save(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # The rejudge changed no value; a save that changes only how the task
    # scores afterwards regrades nothing, and the rejudge's summary still
    # reads what the rejudge did.
    await _submit(setup, acme, entered, clock, 1)
    await _stands(setup, 1, **RIGHT)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    rejudged = await grading.rejudge(setup, manager, entered.task)
    assert rejudged.regrade is not None
    await _stands(setup, 1, **RIGHT)
    request = await _request(setup, entered.task)
    request["scoring"]["values"]["total"] = {"block": "count", "over": {"runs": "all"}}

    raised = await _save(setup, acme, entered.task, {"task.yaml": request_text(request)})
    await checked(setup, entered.task)

    assert not raised.grading_changed
    (summary,) = await regrades.latest(setup, manager, SPRING)
    assert (summary.id, _counts(summary)) == (rejudged.regrade, {ChangeKind.REGRADED: 1})
    (entry,) = await regrades.gradings_of(setup, manager, SPRING, rejudged.regrade)
    change = entry.grading.change
    assert change is not None and change.earlier is not None and change.now is not None
    assert (change.earlier, change.now) == (1, 2)


async def test_a_manager_dismisses_a_regrade_for_everyone(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered, clock, 1)
    await _stands(setup, 1, **RIGHT)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    observer = _held(acme, SUM, Role.OBSERVER)
    rejudged = await grading.rejudge(setup, manager, entered.task)
    assert rejudged.regrade is not None

    with pytest.raises(Forbidden):
        await regrades.dismiss(setup, observer, entered.task, rejudged.regrade)
    with pytest.raises(NotFound):
        await regrades.dismiss(setup, manager, entered.task, uuid.uuid4())
    await regrades.dismiss(setup, manager, entered.task, rejudged.regrade)
    await regrades.dismiss(setup, manager, entered.task, rejudged.regrade)

    assert await regrades.latest(setup, observer, SPRING) == ()
    # Its gradings still read by the regrade.
    assert len(await regrades.gradings_of(setup, observer, SPRING, rejudged.regrade)) == 1
    # A newer regrade shows again.
    await _stands(setup, 1, **RIGHT)
    again = await grading.rejudge(setup, manager, entered.task)
    (summary,) = await regrades.latest(setup, observer, SPRING)
    assert summary.id == again.regrade


async def test_a_rejudge_that_makes_nothing_is_no_regrade(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)

    rejudged = await grading.rejudge(setup, manager, entered.task)

    assert (rejudged.queued, rejudged.regrade) == (0, None)
    assert await regrades.latest(setup, manager, SPRING) == ()


async def test_a_regrade_of_a_task_not_observed_reads_as_none(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered, clock, 1)
    await _stands(setup, 1, **RIGHT)
    manager = await organiser(setup, acme.fake, 7, SUM, Role.MANAGER)
    rejudged = await grading.rejudge(setup, manager, entered.task)
    assert rejudged.regrade is not None
    other = _held(acme, Scope("acme", "spring", "other"), Role.MANAGER)

    assert await regrades.latest(setup, other, SPRING) == ()
    assert await regrades.gradings_of(setup, other, SPRING, rejudged.regrade) == ()
    assert await regrades.gradings_of(setup, manager, SPRING, uuid.uuid4()) == ()

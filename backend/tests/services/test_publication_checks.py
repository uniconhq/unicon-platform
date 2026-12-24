"""A task's gradings and saves as runs of its workflows, against the fake CI:
what each run grades, who reads what of it, retries, a save's check before
it takes over, and a regrade's summary.
"""

import json
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.services.conftest import (
    ACME,
    RUNNING,
    SPRING,
    Acme,
    checked,
    organiser,
    reached,
    released,
    retried,
    signed_in,
    upload,
)
from tests.services.test_read_artifacts import (
    CODE,
    R1,
    R2,
    R3,
    R4,
    Islands,
    _batch,
    _built,
    _islands,
    _report,
    _row,
    _runs,
    _save,
    _step,
    _stored,
    _to_run,
)
from tests.services.test_run_task_saves import TASKS, _workflow_files
from tests.test_run_task import (
    ISLANDS_AFTER,
    ISLANDS_ALWAYS,
    JUDGE_MANIFEST,
    JUDGED,
    JUDGED_TASK,
    TITLED,
    built_in,
)
from unicon.adapters.ci.fake import FAKE_SPEC
from unicon.db.tables import Grading, Regrade
from unicon.db.tables import Submission as SubmissionRow
from unicon.db.tables.contestants import Contestant
from unicon.domain.content import Edit
from unicon.domain.errors import (
    ConfirmationRequired,
    Forbidden,
    NotFound,
    Unavailable,
)
from unicon.domain.grading import (
    GRADE_FILE,
    GradingStatus,
)
from unicon.domain.identity import PLATFORM, User
from unicon.domain.ids import PipelineId, TaskId
from unicon.domain.keys import key_from_name
from unicon.domain.leaderboards import Counted
from unicon.domain.live import Audience, Nudge, NudgeKind, hears
from unicon.domain.machines import (
    OURS,
    OUTDATED,
    STANDARD,
    Ask,
    Spec,
    labels_of,
    no_machine,
    org_label,
)
from unicon.domain.names import ContestantOwner
from unicon.domain.publication_record import FailedProgram
from unicon.domain.regrades import ValueChange
from unicon.domain.roles import Role, RoleGrant, Scope, task_scope
from unicon.domain.run_plan import PipelineKind
from unicon.domain.run_showing import TextAt
from unicon.domain.run_workflow import WallLimit
from unicon.domain.submission_state import SubmissionState
from unicon.domain.submissions import SubmittedInput
from unicon.domain.yaml_models import Path, Problem
from unicon.runtime.context import Context
from unicon.runtime.memo import Memo
from unicon.runtime.setup import Setup
from unicon.services import grading, submissions, tasks
from unicon.services.access import Organiser
from unicon.services.grading import concluding, ending, publication_checks
from unicon.services.grading.attempts import stop
from unicon.services.grading.rows import finish
from unicon.services.publications import contestant_view, task_files
from unicon.services.results import leaderboards, regrades
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import Draft, Published
from unicon.settings import Settings
from unicon.testing import (
    APP_URL,
    CALLBACK_PATH,
    FORGEJO_URL,
    FakeClock,
    register_contestant,
    save_task,
    settings_for_tests,
)

LIVE = RUNNING.format(visibility="everyone") + "  - id: islands\n"
ISLANDS = Scope("acme", "spring", "islands")
NOTHING_EARLY = TASKS["islands"][0].replace(
    ISLANDS_ALWAYS, "    always:\n      runs: [{of: sample_tests, fields: [input, answer]}]\n"
)
LOG_SHOWN = TASKS["islands"][0].replace(
    "values: [sample_score, sample_time]\n",
    "values: [sample_score, sample_time]\n      outputs: [log, compiled]\n",
)
"""islands showing the compile log, a report solution gives once for its
batch, and `compiled`."""
_CLASSIC_FILES = built_in("unicon/classic@v6")[1]
DETAILED = _workflow_files(
    {
        **_CLASSIC_FILES,
        "request.yaml": _CLASSIC_FILES["request.yaml"]
        + b'  detail: {from: "${{ steps.compare.detail }}", title: Detail}\n',
        "diff/program.yaml": _CLASSIC_FILES["diff/program.yaml"] + b"  detail: {type: text}\n",
    }
)
"""islands' workflow with its checker saying how it judged each run in a
text, `detail`."""
DETAIL_SHOWN = LOG_SHOWN.replace(
    "fields: [input, answer, verdict, score, time_ms]",
    "fields: [input, answer, verdict, detail, score, time_ms]",
).replace("fields: [verdict, score, time_ms]", "fields: [verdict, detail, score, time_ms]")
"""LOG_SHOWN showing each run's detail beside its verdict."""
_SOLUTION_MEMORY = b"      memory_limit: ${{ inputs.memory_limit }}\n"
GPU_FILES = _workflow_files(
    {
        **_CLASSIC_FILES,
        "request.yaml": _CLASSIC_FILES["request.yaml"].replace(
            _SOLUTION_MEMORY, _SOLUTION_MEMORY + b"      gpus: 1\n      gpu_memory: 2000\n"
        ),
    }
)
"""islands' workflow with its solution asking for a GPU of 2000 MB."""
GPU_SPEC = Spec(memory_mb=8192, cores=8, disk_gb=100, gpus=1, gpu_memory_mb=24564, cuda=13)


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        retry_failed=True,
    )


async def _v2(acme: Acme, islands: Islands) -> str:
    """islands' task.yaml over `unicon/islands@v2`, made with its checker
    changed."""
    _, draft = await acme.fake.workflows.read_workflow_draft(
        PLATFORM, islands.workflow, "diff/diff.py"
    )
    await acme.fake.workflows.write_workflow_file(
        PLATFORM,
        islands.workflow,
        "diff/diff.py",
        draft.content + b"# changed\n",
        expected=draft.token,
        message="Changed",
    )
    await acme.fake.workflows.create_workflow_version(PLATFORM, islands.workflow, "v2")
    return TASKS["islands"][0].replace("unicon/islands@v1", "unicon/islands@v2")


async def _checked(
    setup: Setup,
    acme: Acme,
    text: str = TASKS["islands"][0],
    contest: str = LIVE,
    workflow_files: Mapping[str, bytes] | None = None,
) -> Islands:
    """islands published in a running contest, its save pipeline run and
    reported, so its publication has taken over."""
    islands = await _islands(setup, acme, text=text, contest=contest, workflow_files=workflow_files)
    [save] = await _rows(setup, "save")
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()
    return islands


async def _submit(setup: Setup, acme: Acme, islands: Islands, user: int = 8) -> Any:
    """A submission of islands by a new contestant, signed in as `user`."""
    await register_contestant(setup, SPRING, user)
    session = await signed_in(setup, acme.fake, user)
    made = await upload(setup, acme.fake, session, islands.task, CODE, input="code")
    await submissions.submit(
        setup,
        await reached(setup, session, islands.task),
        {"code": SubmittedInput(uploads=(made.id,)), "language": SubmittedInput(value="python")},
        idempotency_key=uuid.uuid4().hex,
    )
    await setup.settle()
    return session


async def _rows(setup: Setup, pipeline: PipelineKind) -> list[Grading]:
    """The rows of a pipeline as they were queued, those queued at one
    instant of the test's clock by publication, submission and attempt.
    """
    async with setup.unit_of_work() as ctx:
        return list(
            await ctx.db.scalars(
                select(Grading)
                .where(Grading.pipeline == pipeline)
                .order_by(
                    Grading.queued_at,
                    Grading.publication_id,
                    Grading.submission_id,
                    Grading.attempt,
                )
            )
        )


EVERY = (R1, R2, R3, R4)
"""Every run of islands, in the order its grading runs them."""


async def _graded(
    setup: Setup,
    acme: Acme,
    row: uuid.UUID,
    wrong: Collection[str] = (),
    detail: bool = False,
) -> GradingStatus:
    """The row's pipeline run to its report, each run right but those
    `wrong` names, the checker saying so in a text too with `detail`."""
    await _step(setup, acme, row, "grading", "solution", _batch())
    await _step(
        setup, acme, row, "grading", "compare", _batch(score=True, wrong=wrong, detail=detail)
    )
    status = await _report(setup, row, "grading")
    await setup.settle()
    return status


async def _fault(setup: Setup, acme: Acme, row: uuid.UUID, pipeline: PipelineKind) -> None:
    """The row's first step writing an `outputs.json` that does not read,
    and its report."""
    await _step(setup, acme, row, pipeline, "solution", lambda job: {"outputs.json": b"{"})
    assert await _report(setup, row, pipeline) is GradingStatus.SYSTEM_ERROR
    await setup.settle()


def _ends(row: Grading) -> list[tuple[str, str | None, Any]]:
    """Each run of the row's result: its id, its state and its score."""
    assert row.result is not None
    return [
        (run["id"], run.get("state"), run["reports"].get("score")) for run in row.result["runs"]
    ]


async def _seen(setup: Setup, session: Any, islands: Islands) -> list[Any]:
    """Each submission's grading as its contestant sees it: attempt and
    state."""
    found = await submissions.mine(setup, await released(setup, session, islands.task))
    return [(each.grading.attempt, each.grading.status) if each.grading else None for each in found]


async def test_islands_runs_one_run_of_its_grade_workflow_on_a_machine_its_size(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    session = await _submit(setup, acme, islands)

    [row] = await _rows(setup, "grading")
    assert row.status == GradingStatus.DISPATCHED and row.pipeline_id is not None
    run = acme.fake.ci.pipelines[PipelineId(row.pipeline_id)]
    assert (run.task, run.dispatch.workflow, run.run.runs_on) == (
        islands.task,
        GRADE_FILE,
        ("mem-1gb", "cores-1", OURS),
    )
    assert (run.dispatch.grading, run.dispatch.submission) == (row.id, row.submission_id)
    assert await _to_run(setup, row.id, "grading") == ["solution", "compare"]

    assert await _graded(setup, acme, row.id) is GradingStatus.DONE

    assert _ends(await _row(setup, row.id)) == [(run, None, 1) for run in EVERY]
    assert await _seen(setup, session, islands) == [(1, SubmissionState.GRADED)]


async def _grading(setup: Setup, session: Any, islands: Any) -> submissions.Result:
    [found] = await submissions.mine(setup, await released(setup, session, islands.task))
    assert found.grading is not None
    return found.grading


def _runs_seen(grading: submissions.Result) -> list[tuple[str, int, Any]]:
    """Each run shown: its group, its place and its score, if shown."""
    return [
        (
            run["group"],
            run["place"],
            next((each["number"] for each in run["reports"] if each["title"] == "score"), None),
        )
        for run in grading.runs
    ]


BEFORE_CLOSE = datetime(2026, 9, 26, 14, 50, tzinfo=UTC)
AFTER_CLOSE = datetime(2026, 9, 26, 15, 5, tzinfo=UTC)


async def _checked_again(setup: Setup, acme: Acme) -> None:
    """The latest save row's build run and reported, so its publication
    takes over: no save reuses an earlier one's."""
    [*_, save] = await _rows(setup, "save")
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()


async def _graded_submission(
    setup: Setup,
    acme: Acme,
    text: str = TASKS["islands"][0],
    contest: str = LIVE,
    workflow_files: Mapping[str, bytes] | None = None,
) -> Any:
    """islands as `text` has it in the contest `contest`, one submission
    graded before the close; the contestant's session."""
    islands = await _checked(setup, acme, text, contest, workflow_files)
    session = await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    detail = workflow_files is not None
    assert await _graded(setup, acme, row.id, detail=detail) is GradingStatus.DONE
    return islands, session


async def test_the_contestant_reads_the_runs_shown_always_and_after_the_deadline(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)
    session = await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _graded(setup, acme, row.id)

    grading = await _grading(setup, session, islands)
    assert grading.status == SubmissionState.GRADED
    assert _runs_seen(grading) == [("sample_tests", 1, 1), ("sample_tests", 2, 1)]
    assert set(grading.runs[0]) == {"group", "place", "key", "reports", "outcomes", "texts"}
    assert grading.runs[0]["outcomes"] == [
        {"title": "verdict", "word": "accepted", "colour": "green"}
    ]
    assert grading.runs[0]["texts"] == {}
    assert grading.runs[0]["key"] == {
        "input": {"file": "samples/1.in"},
        "answer": {"file": "samples/1.ans"},
    }
    # Exactly the fields the run entry lists: score and time_ms, not the
    # memory used nor the log the workflow also gives.
    assert grading.runs[0]["reports"] == [
        {"title": "score", "unit": None, "number": 1},
        {"title": "Run time", "unit": "ms", "number": 12},
    ]
    # When the page reads it again, its hidden runs then shown.
    assert grading.reveal_at is not None and BEFORE_CLOSE < grading.reveal_at <= AFTER_CLOSE

    clock.set(AFTER_CLOSE)
    grading = await _grading(setup, session, islands)
    assert grading.status == SubmissionState.GRADED
    assert grading.reveal_at is None
    assert _runs_seen(grading) == [
        ("sample_tests", 1, 1),
        ("sample_tests", 2, 1),
        ("all", 1, 1),
        ("all", 2, 1),
        ("all", 3, 1),
        ("all", 4, 1),
    ]
    # No run entry lists the input of all, so a run's key never names its files.
    assert [run["key"] for run in grading.runs[4:]] == [
        {},
        {},
    ]


VALUES_ONLY = (
    TASKS["islands"][0]
    .replace(ISLANDS_ALWAYS, "    always:\n      values: [sample_score]\n")
    .replace(
        ISLANDS_AFTER,
        "    after_release:\n"
        "      values: [total]\n"
        "      runs:\n"
        "        - {of: st1_tests, fields: [verdict, score]}\n"
        "        - {of: st2_tests, fields: [verdict, score]}\n",
    )
)
"""islands showing values alone, and groups only on a release."""


async def test_a_value_shown_shows_no_run_and_runs_after_release_none_before_a_release(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands, session = await _graded_submission(setup, acme, VALUES_ONLY)
    assert (await _grading(setup, session, islands)).runs == ()
    clock.set(AFTER_CLOSE)
    assert (await _grading(setup, session, islands)).runs == ()


async def test_a_group_moved_to_always_shows_its_hidden_runs_at_once(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands, session = await _graded_submission(setup, acme)
    text = TASKS["islands"][0].replace(
        "{of: sample_tests, fields: [input, answer, verdict, score, time_ms]}",
        "{of: sample_tests, fields: [input, answer, verdict, score, time_ms]}, "
        "{of: st2_tests, fields: [input, verdict, score, time_ms]}",
    )
    await _save(setup, acme, islands.task, {"task.yaml": text.encode()})
    await setup.settle()
    await _checked_again(setup, acme)

    grading = await _grading(setup, session, islands)
    assert _runs_seen(grading) == [
        ("sample_tests", 1, 1),
        ("sample_tests", 2, 1),
        ("st2_tests", 1, 1),
        ("st2_tests", 2, 1),
    ]
    # The run entry shows the input of each of its runs.
    assert [run["key"] for run in grading.runs[2:]] == [
        {"input": {"file": "tests/3.in"}},
        {"input": {"file": "tests/4.in"}},
    ]


TOTALS = LIVE + (
    "leaderboards:\n"
    "  totals:\n"
    "    audience: {who: contestants, rows: own}\n"
    "    columns:\n"
    "      total: {value: [{block: latest, from: {results: islands}}, total]}\n"
    "    display: [total]\n"
)
"""A leaderboard each contestant reads alone, over their latest submission's
total."""


async def test_a_value_moved_to_always_is_missing_until_the_reveal_where_it_read_hidden_runs(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    # st1, st2 and total read runs this grading's plan hid.
    clock.set(BEFORE_CLOSE)
    islands, session = await _graded_submission(setup, acme, contest=TOTALS)
    text = (
        TASKS["islands"][0]
        .replace(
            "values: [sample_score, sample_time]",
            "values: [sample_score, sample_time, st1, st2, total]",
        )
        .replace("      values: [st1, st2, total]\n", "")
    )
    await _save(setup, acme, islands.task, {"task.yaml": text.encode()})
    await setup.settle()
    await _checked_again(setup, acme)
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None

    before = _values(await _grading(setup, session, islands))
    [own] = await leaderboards.seen(setup, session, SPRING)
    organised = await submissions.organised(
        setup, manager, islands.task, ContestantOwner(contestant), 1
    )
    clock.set(AFTER_CLOSE)
    after = _values(await _grading(setup, session, islands))
    [revealed] = await leaderboards.seen(setup, session, SPRING)

    # Missing, not 0 from hidden runs read as never run, nor told waiting.
    assert before == {"sample_score": 1, "sample_time": 12, "st1": None, "st2": None, "total": None}
    assert own.rows[0].cells[0].number is None and not own.rows[0].cells[0].waiting
    assert organised.grading is not None
    assert {value.name: value.number for value in organised.grading.run_values}["total"] == 100
    assert after["total"] == 100
    assert revealed.rows[0].cells[0].number == 100


async def test_organisers_read_every_run_of_the_row_with_its_id(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands, _ = await _graded_submission(setup, acme, VALUES_ONLY)
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None
    graded = await submissions.organised(
        setup, manager, islands.task, ContestantOwner(contestant), 1
    )
    assert graded.grading is not None
    assert [(run["id"], run["place"]) for run in graded.grading.runs] == [
        (R1, 1),
        (R2, 2),
        (R3, 3),
        (R4, 4),
    ]


def _values(grading: submissions.Result) -> dict[str, Any]:
    """Each value shown: its number, or `waiting`."""
    return {
        value.name: "waiting" if value.waiting else value.number for value in grading.run_values
    }


async def test_islands_values_are_worked_out_from_the_row_as_show_lists_them(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, LOG_SHOWN)
    session = await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    assert await _graded(setup, acme, row.id, wrong={R4}) is GradingStatus.DONE

    grading = await _grading(setup, session, islands)
    assert _values(grading) == {"sample_score": 1, "sample_time": 12}
    assert grading.compiled == 1 and set(grading.once["texts"]) == {"log"}
    assert grading.facts == {}

    clock.set(AFTER_CLOSE)
    grading = await _grading(setup, session, islands)
    # R4's checker scored it 0.
    assert _values(grading) == {
        "sample_score": 1,
        "sample_time": 12,
        "st1": 1,
        "st2": 0,
        "total": 40,
    }
    assert all(not value.self_reported for value in grading.run_values)


async def test_organisers_read_every_value_at_once_with_what_it_read_and_the_facts(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(datetime(2026, 9, 26, 14, 30, tzinfo=UTC))
    due = LIVE + "    due: 2026-09-26T14:00:00Z\n"
    islands = await _checked(setup, acme, contest=due)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _graded(setup, acme, row.id, wrong={R4})
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None

    async def read() -> submissions.Result:
        graded = await submissions.organised(
            setup, manager, islands.task, ContestantOwner(contestant), 1
        )
        assert graded.grading is not None
        return graded.grading

    grading = await read()
    # Before the close, every value, those after it too.
    assert _values(grading) == {
        "sample_score": 1,
        "sample_time": 12,
        "st1": 1,
        "st2": 0,
        "total": 40,
    }
    total = next(value for value in grading.run_values if value.name == "total")
    assert (total.show, total.runs, total.values) == (
        "after_deadline",
        (R3, R4),
        ("st1", "st2"),
    )
    assert grading.facts == {
        "seconds_late": 1800,
        "seconds": 4 * 3600 + 1800,
        "compiled": 1,
    }
    # An extension moves the contestant's due, and seconds_late with it, on
    # read.
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(
            update(Contestant).where(Contestant.id == contestant).values(time_extension_seconds=600)
        )
    assert (await read()).facts["seconds_late"] == Fraction(1200)


async def test_an_early_fault_is_told_being_checked_with_its_runs(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)
    session = await _submit(setup, acme, islands)
    [first] = await _rows(setup, "grading")
    await _fault(setup, acme, first.id, "grading")
    await retried(setup, clock)
    [_, second] = await _rows(setup, "grading")
    await _fault(setup, acme, second.id, "grading")

    grading = await _grading(setup, session, islands)
    assert grading.status == SubmissionState.DELAYED
    assert _values(grading) == {"sample_score": "waiting", "sample_time": "waiting"}
    assert _runs_seen(grading) == [("sample_tests", 1, None), ("sample_tests", 2, None)]


def _without(run: str, write: Callable[..., Any]) -> Callable[..., Any]:
    """`write`'s batch giving nothing for `run`."""

    def without(job: Mapping[str, Any]) -> Any:
        written = dict(write(job))
        document = json.loads(written["outputs.json"])
        document["batch"] = [entry for entry in document["batch"] if entry["run"] != run]
        written["outputs.json"] = json.dumps(document).encode()
        return written

    return without


async def test_a_fault_on_a_hidden_run_alone_is_told_only_once_its_runs_are_shown(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    # compare gives nothing for R4 in both attempts, so the row
    # fails on R4 alone. Until the reveal, the submission is judged by its
    # shown runs and the steps done once alone, so it reads as graded.
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)
    other = await _submit(setup, acme, islands)
    for attempt in (1, 2):
        row = (await _rows(setup, "grading"))[-1]
        assert row.attempt == attempt
        await _step(setup, acme, row.id, "grading", "solution", _batch())
        await _step(setup, acme, row.id, "grading", "compare", _without(R4, _batch(score=True)))
        assert await _report(setup, row.id, "grading") is GradingStatus.SYSTEM_ERROR
        await retried(setup, clock)
    [*_, failed] = await _rows(setup, "grading")
    assert _ends(failed) == [
        (R1, None, 1),
        (R2, None, 1),
        (R3, None, 1),
        (R4, "system_error", None),
    ]
    found = await _grading(setup, other, islands)
    assert (found.status, _values(found)) == (
        SubmissionState.GRADED,
        {"sample_score": 1, "sample_time": 12},
    )
    clock.set(AFTER_CLOSE)
    found = await _grading(setup, other, islands)
    assert found.status == SubmissionState.DELAYED
    assert _values(found) == {
        "sample_score": 1,
        "sample_time": 12,
        "st1": 1,
        "st2": "waiting",
        "total": "waiting",
    }


async def test_a_contestant_reads_only_the_texts_their_result_shows_them_by_where(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands, session = await _graded_submission(setup, acme, DETAIL_SHOWN, LIVE, DETAILED)
    grading = await _grading(setup, session, islands)
    # No stored output's id reaches the contestant: a text is read by where it is shown.
    assert (grading.runs[0]["texts"], grading.once["texts"]) == ({"detail": {}}, {"log": {}})
    assert "output" not in repr((grading.runs, grading.once))
    [row] = await _rows(setup, "grading")
    assert row.result is not None
    hidden = row.result["runs"][2]["texts"]["detail"]
    late_verdict = TextAt("all", 3, "detail")

    read = await submissions.read_text(
        setup, await released(setup, session, islands.task), 1, TextAt("sample_tests", 1, "detail")
    )
    assert read == "accepted"
    log = TextAt(None, None, "log")
    assert (
        await submissions.read_text(setup, await released(setup, session, islands.task), 1, log)
        == "built"
    )
    for at in (
        late_verdict,
        TextAt("sample_tests", 1, "score"),
        TextAt("sample_tests", 1, "verdict"),
        TextAt("sample_tests", 9, "detail"),
    ):
        with pytest.raises(NotFound, match="no such text"):
            await submissions.read_text(setup, await released(setup, session, islands.task), 1, at)
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None
    organised = await submissions.read_organised_text(
        setup, manager, islands.task, ContestantOwner(contestant), 1, hidden["output"], "detail"
    )
    assert organised == "accepted"
    with pytest.raises(NotFound, match="no such text"):
        await submissions.read_organised_text(
            setup, manager, islands.task, ContestantOwner(contestant), 1, hidden["output"], "score"
        )
    clock.set(AFTER_CLOSE)
    assert (
        await submissions.read_text(
            setup, await released(setup, session, islands.task), 1, late_verdict
        )
        == "accepted"
    )


async def test_a_report_of_a_step_done_once_reaches_a_contestant_only_when_show_lists_it(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands, session = await _graded_submission(setup, acme)
    log = TextAt(None, None, "log")

    grading = await _grading(setup, session, islands)
    # Nor is compiled shown where show does not list it.
    assert grading.runs and grading.compiled is None
    nothing: dict[str, dict[str, object]] = {"reports": {}, "outcomes": {}, "texts": {}}
    assert grading.once == nothing
    with pytest.raises(NotFound, match="no such text"):
        await submissions.read_text(setup, await released(setup, session, islands.task), 1, log)
    clock.set(AFTER_CLOSE)
    assert (await _grading(setup, session, islands)).once == nothing
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None
    graded = await submissions.organised(
        setup, manager, islands.task, ContestantOwner(contestant), 1
    )
    assert graded.grading is not None and set(graded.grading.once["texts"]) == {"log"}


async def test_a_managers_retry_takes_nothing_away_while_it_runs(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands, session = await _graded_submission(setup, acme)
    [row] = await _rows(setup, "grading")
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)

    await grading.retry(setup, manager, row.id)

    assert [row.attempt for row in await _rows(setup, "grading")] == [1, 2]
    clock.set(AFTER_CLOSE)
    shown = await _grading(setup, session, islands)
    assert shown.status == SubmissionState.GRADED
    assert _values(shown)["total"] == 100


async def test_a_compile_error_ends_every_run(setup: Setup, acme: Acme, spring: str) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")

    # solution compiles once for its batch, and every item says it did not.
    failed = dict.fromkeys(EVERY, "compile_error")
    await _step(setup, acme, row.id, "grading", "solution", _batch(failed, log="main.py:1: no"))
    assert _runs(await _step(setup, acme, row.id, "grading", "compare", _batch())) == []
    assert await _report(setup, row.id, "grading") is GradingStatus.DONE
    await setup.settle()

    [done] = await _rows(setup, "grading")
    assert _ends(done) == [(run, None, None) for run in EVERY]
    assert done.result is not None
    assert done.result["once"]["steps"]["solution"] == "compile_error"
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None
    graded = await submissions.organised(
        setup, manager, islands.task, ContestantOwner(contestant), 1
    )
    assert graded.grading is not None and graded.grading.compiled == 0


async def test_a_system_error_is_retried_once(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [first] = await _rows(setup, "grading")

    await _fault(setup, acme, first.id, "grading")
    await retried(setup, clock)
    [_, second] = await _rows(setup, "grading")
    assert (second.attempt, second.automatic, second.status) == (
        2,
        True,
        GradingStatus.DISPATCHED,
    )
    await _fault(setup, acme, second.id, "grading")

    assert len(await _rows(setup, "grading")) == 2
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    await grading.cancel(setup, manager, second.id, "The judge was down.")
    assert len(await _rows(setup, "grading")) == 2


async def test_a_lost_retry_is_settled_by_the_sweep_and_not_tried_again(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    islands = await _checked(setup, acme)
    session = await _submit(setup, acme, islands)
    [first] = await _rows(setup, "grading")
    await _fault(setup, acme, first.id, "grading")
    await retried(setup, clock)
    [_, second] = await _rows(setup, "grading")
    assert (second.attempt, second.automatic) == (2, True)

    acme.fake.ci.abandon()
    await grading.sweep(setup)
    await setup.settle()

    assert await _seen(setup, session, islands) == [(2, SubmissionState.DELAYED)]
    assert len(await _rows(setup, "grading")) == 2


async def test_a_retry_of_a_row_that_ended_done_runs_every_step_again(
    setup: Setup, acme: Acme, spring: str
) -> None:
    # Nothing is reused, so a retry of a row that ended done starts
    # its pipeline again rather than ending at once.
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    assert await _graded(setup, acme, row.id) is GradingStatus.DONE
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)

    retried = await grading.retry(setup, manager, row.id)
    await setup.settle()

    assert (await _row(setup, retried.id)).status == GradingStatus.DISPATCHED
    assert await _to_run(setup, retried.id, "grading") == ["solution", "compare"]


async def test_a_task_with_nothing_shown_during_the_contest_is_told_as_submitted_until_the_reveal(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, NOTHING_EARLY)
    session = await _submit(setup, acme, islands)

    [row] = await _rows(setup, "grading")
    assert row.status == GradingStatus.DISPATCHED
    assert await _to_run(setup, row.id, "grading") == ["solution", "compare"]
    assert await _seen(setup, session, islands) == [(1, SubmissionState.GRADING)]
    # Submitted, results after the contest, once graded: graded would read
    # as nothing run.
    assert await _graded(setup, acme, row.id) is GradingStatus.DONE
    assert await _seen(setup, session, islands) == [(1, SubmissionState.SUBMITTED)]
    clock.set(AFTER_CLOSE)
    assert await _seen(setup, session, islands) == [(1, SubmissionState.GRADED)]


BUILT_LATE = NOTHING_EARLY.replace(
    "  values:\n", "  values:\n    built: {fact: compiled}\n"
).replace("values: [st1, st2, total]", "values: [st1, st2, total, built]")
"""islands with nothing shown during the contest and a value reading
`compiled` shown after the close."""
BUILT_LEADERBOARD = (
    LIVE
    + "leaderboards:\n  built:\n    audience: {who: organisers}\n    columns:\n"
    + "      c: {value: [{block: latest, from: {results: islands}}, compiled]}\n"
    + "    display: [c]\n"
)
"""A leaderboard for organisers reading the latest submission's `compiled`."""


async def test_compiled_waits_for_every_reader_until_the_row_that_compiles_has_run(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, BUILT_LATE, contest=BUILT_LEADERBOARD)
    session = await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    observer = await _observer(setup, acme)
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    async with setup.unit_of_work() as ctx:
        contestant = await ctx.db.scalar(select(Contestant.id))
    assert contestant is not None

    async def read() -> tuple[Any, ...]:
        graded = await submissions.organised(
            setup, manager, islands.task, ContestantOwner(contestant), 1
        )
        assert graded.grading is not None
        [leaderboard] = await leaderboards.seen(setup, observer, SPRING, "built")
        mine = _values(await _grading(setup, session, islands)).get("built")
        built = _values(graded.grading).get("built")
        cell = leaderboard.rows[0].cells[0]
        return built, graded.grading.compiled, cell.number, cell.waiting, mine

    # While the row runs, no reader is given a value, and the leaderboard's
    # cell waits, never 1.
    waiting = (Counted("islands", 1),)
    assert await read() == (None, None, None, waiting, None)
    clock.set(AFTER_CLOSE)
    assert await read() == (None, None, None, waiting, None)
    assert await _graded(setup, acme, row.id) is GradingStatus.DONE
    assert await read() == (1, 1, 1, (), 1)


BROKEN_LOG = "diff.py:52: SyntaxError: '(' was never closed"
"""What the build of a broken checker prints."""


async def test_a_save_whose_checker_does_not_compile_is_refused_and_the_old_version_grades(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    _, draft = await acme.fake.workflows.read_workflow_draft(
        PLATFORM, islands.workflow, "diff/diff.py"
    )
    await acme.fake.workflows.write_workflow_file(
        PLATFORM,
        islands.workflow,
        "diff/diff.py",
        draft.content + b"(\n",
        expected=draft.token,
        message="Broken",
    )
    await acme.fake.workflows.create_workflow_version(PLATFORM, islands.workflow, "v2")
    text = TASKS["islands"][0].replace("unicon/islands@v1", "unicon/islands@v2")
    saved = await _save(setup, acme, islands.task, {"task.yaml": text.encode()})

    assert saved.check == "checking"
    _, save = await _rows(setup, "save")
    assert (save.publication_id, save.status) == (saved.publication, GradingStatus.DISPATCHED)
    await _step(setup, acme, save.id, "save", "build-compare", _built("compile_error", BROKEN_LOG))
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()

    # The build's compile error is told once, and its log is kept with
    # what the step gave.
    refused = await _row(setup, save.id)
    assert refused.result is not None
    assert refused.result["once"]["steps"] == {"build-compare": "compile_error"}
    [built] = await _stored(setup, grading_id=save.id, step="build-compare")
    assert built.outputs["log"] == BROKEN_LOG
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == islands.publication
    await _submit(setup, acme, islands)
    [graded] = await _rows(setup, "grading")
    assert graded.publication_id == islands.publication
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    listed = await tasks.list_publications(setup, manager, islands.task)
    assert [each.check for each in listed] == [None, "refused"]
    assert listed[1].failed_programs == (FailedProgram("compare", ("diff/",), BROKEN_LOG),)
    assert listed[1].failed_checks == ()
    state = await tasks.state(setup, manager, islands.task)
    assert state.latest is not None and state.latest.check == "refused"
    assert state.latest.failed_programs == listed[1].failed_programs

    again = await _save(setup, acme, islands.task, {})
    assert (again.publication, again.check) == (saved.publication, "checking")
    *_, checking = await _rows(setup, "save")
    assert (checking.publication_id, checking.attempt) == (saved.publication, 2)


async def _held_back_then_checked(setup: Setup, acme: Acme, islands: Islands) -> None:
    """A task's save that failed once its publication was made: the
    task stays as the publication before froze it, shown to its organisers
    as unchecked, until a save of the same files queues its check, which
    lets it take over once it passes."""
    made = await acme.fake.workspaces.list_publications(islands.task)
    assert [each.id for each in made][:-1] == [islands.publication]
    assert made[-1].checked_first
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == islands.publication
    assert [row.publication_id for row in await _rows(setup, "save")] == [islands.publication]
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    listed = await tasks.list_publications(setup, manager, islands.task)
    assert [each.check for each in listed] == [None, "unchecked"]

    again = await _save(setup, acme, islands.task, {})

    assert (again.publication, again.check) == (made[-1].id, "checking")
    _, save = await _rows(setup, "save")
    assert (save.publication_id, save.attempt) == (made[-1].id, 1)
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == made[-1].id


async def test_a_save_that_fails_once_it_published_leaves_its_publication_held_until_checked(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    text = await _v2(acme, islands)

    async def down(*_args: Any, **_kwargs: Any) -> None:
        raise Unavailable("Forgejo did not answer.")

    monkeypatch.setattr(publication_checks, "queue_save", down)
    with pytest.raises(Unavailable):
        await _save(setup, acme, islands.task, {"task.yaml": text.encode()})
    monkeypatch.undo()

    await _held_back_then_checked(setup, acme, islands)


class _Killed(Exception):
    """The process stopping in the middle of a save."""


async def test_a_save_cut_off_by_a_restart_once_it_published_leaves_its_publication_held(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    text = await _v2(acme, islands)

    async def killed(*_args: Any, **_kwargs: Any) -> None:
        raise _Killed

    monkeypatch.setattr(publication_checks, "queue_save", killed)
    with pytest.raises(_Killed):
        await _save(setup, acme, islands.task, {"task.yaml": text.encode()})
    monkeypatch.undo()
    await setup.stop()

    restarted = Setup.build(
        setup.settings,
        callback_path=CALLBACK_PATH,
        adapters=acme.fake,
        clock=clock,
        keys=key_from_name,
    )
    try:
        await _held_back_then_checked(restarted, acme, islands)
    finally:
        await restarted.stop()


async def test_a_lost_save_row_is_settled_by_the_sweep_and_tried_again(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    islands = await _checked(setup, acme)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    acme.fake.ci.abandon()
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)

    await grading.sweep(setup)
    await setup.settle()
    listed = await tasks.list_publications(setup, manager, islands.task)

    assert [each.check for each in listed] == [None, "checking"]
    *_, retried = await _rows(setup, "save")
    assert (retried.attempt, retried.automatic) == (2, True)


async def test_a_save_while_another_is_checked_is_compared_with_what_contestants_are_graded_on(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    checker = await _save(
        setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()}
    )
    typo = await _save(setup, acme, islands.task, {"statement.md": b"# Islands, typo fixed\n"})

    assert typo.grading_changed
    _, replaced, save = await _rows(setup, "save")
    assert (replaced.publication_id, replaced.status) == (
        checker.publication,
        GradingStatus.CANCELLED,
    )
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()

    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == typo.publication
    first, regraded = await _rows(setup, "grading")
    assert (first.publication_id, regraded.publication_id) == (
        islands.publication,
        typo.publication,
    )
    assert (await _row(setup, save.id)).live_at is not None


async def test_a_regrade_after_a_checker_change_is_said_at_the_save(
    setup: Setup, acme: Acme, spring: str
) -> None:
    # Nothing is reused: the regrade runs every step again, which the save says.
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [graded] = await _rows(setup, "grading")
    await _graded(setup, acme, graded.id)
    saved = await _save(
        setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()}
    )
    assert isinstance(saved, Published)
    # Nothing is queued until the save's check passes, which the effect says,
    # with the steps each submission runs again.
    assert (saved.regraded, saved.effect.summary, saved.effect.runs_again) == (
        0,
        "Results change.",
        (
            "Once the save's check passes, 1 submission is graded again, running solution "
            "and compare again, for these changes:",
            "The workflow changed from unicon/islands@v1 to unicon/islands@v2.",
            "The workflow's file diff/diff.py changed.",
        ),
    )
    _, save = await _rows(setup, "save")
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()

    _, regraded = await _rows(setup, "grading")
    assert regraded.pipeline_id is not None and regraded.pipeline_id != graded.pipeline_id
    run = acme.fake.ci.pipelines[PipelineId(regraded.pipeline_id)]
    assert (run.dispatch.grading, run.dispatch.publication) == (
        regraded.id,
        regraded.publication_id,
    )
    assert await _to_run(setup, regraded.id, "grading") == ["solution", "compare"]


async def test_a_check_whose_publication_cannot_go_live_yet_ends_with_the_next_sweep(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its end, going live and the regrade land together or not at all."""
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    _, save = await _rows(setup, "save")

    async def down(*_: Any, **__: Any) -> None:
        raise Unavailable("Forgejo did not answer.")

    monkeypatch.setattr(ending, "regrade", down)
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.RUNNING
    monkeypatch.undo()
    during = await _row(setup, save.id)
    assert (during.live_at, during.result) == (None, None)
    assert await _stored(setup, grading_id=save.id) == []
    async with setup.unit_of_work() as ctx:
        assert [each.id for each in await contestant_view.live(ctx, islands.task)] == [
            islands.publication
        ]

    await grading.sweep(setup)
    await setup.settle()

    after = await _row(setup, save.id)
    assert after.status == GradingStatus.DONE and after.live_at is not None
    assert [row.publication_id for row in await _rows(setup, "grading")] == [
        islands.publication,
        save.publication_id,
    ]


async def test_a_later_save_stops_the_retry_of_a_failed_check_and_its_publication_is_replaced(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    await _save(setup, acme, islands.task, {"task.yaml": (await _v2(acme, islands)).encode()})
    _, checker = await _rows(setup, "save")
    assert await _report(setup, checker.id, "save") is GradingStatus.SYSTEM_ERROR
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    retried = await tasks.list_publications(setup, manager, islands.task)

    await _save(setup, acme, islands.task, {"statement.md": b"# Islands, typo fixed\n"})

    listed = await tasks.list_publications(setup, manager, islands.task)
    assert [each.check for each in retried] == [None, "checking"]
    assert [each.check for each in listed] == [None, "replaced", "checking"]
    assert [
        (row.attempt, row.status)
        for row in await _rows(setup, "save")
        if row.publication_id == checker.publication_id
    ] == [(1, GradingStatus.SYSTEM_ERROR), (2, GradingStatus.CANCELLED)]


async def test_a_save_runs_its_save_steps_again_even_when_only_its_statement_changed(
    setup: Setup, acme: Acme, spring: str
) -> None:
    # A save reuses no earlier save's outputs, so its publication
    # takes over only once its own save steps have run.
    islands = await _checked(setup, acme)

    saved = await _save(setup, acme, islands.task, {"statement.md": b"# Islands, again\n"})

    _, save = await _rows(setup, "save")
    assert save.status == GradingStatus.DISPATCHED
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id != saved.publication
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == saved.publication


async def test_a_grading_no_machine_holds_ends_saying_so(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The platform's machines made smaller since the task was saved leave
    its grading nowhere to run, so it is not started. Its publication still
    reads, planned afresh after a restart."""
    islands = await _checked(setup, acme)
    acme.fake.ci.runners.clear()
    acme.fake.ci.machine(None, labels_of(Spec(memory_mb=512, cores=4, disk_gb=10), OURS))
    monkeypatch.setattr(setup, "_memo", Memo(setup.clock))

    await _submit(setup, acme, islands)

    row, retry = await _rows(setup, "grading")
    assert (retry.automatic, retry.status) == (True, GradingStatus.QUEUED)
    assert (row.status, row.error, row.pipeline_id) == (
        GradingStatus.SYSTEM_ERROR,
        no_machine(Ask(memory_mb=544, cores=1)),
        None,
    )
    assert row.error == "No machine this contest grades on has mem-1gb, cores-1."


@pytest.mark.parametrize(
    ("pool", "owner"), [("theirs", ("org-acme",)), ("any", ())], ids=["theirs", "any"]
)
async def test_a_contest_grades_on_the_machines_it_chose(
    setup: Setup, acme: Acme, spring: str, pool: str, owner: tuple[str, ...]
) -> None:
    acme.fake.ci.machine(ACME, labels_of(FAKE_SPEC, org_label(ACME)))
    islands = await _checked(setup, acme, contest=LIVE + f"machines: {pool}\n")

    await _submit(setup, acme, islands)

    [row] = await _rows(setup, "grading")
    assert row.pipeline_id is not None
    assert acme.fake.ci.pipelines[PipelineId(row.pipeline_id)].run.runs_on == (
        "mem-1gb",
        "cores-1",
        *owner,
    )
    assert acme.fake.packages.caps[-1] == 2 * 1024**3


async def test_a_grading_that_uses_a_gpu_runs_on_a_machine_with_one(
    setup: Setup, acme: Acme, spring: str
) -> None:
    acme.fake.ci.machine(None, labels_of(GPU_SPEC, OURS))
    islands = await _checked(setup, acme, workflow_files=GPU_FILES)

    await _submit(setup, acme, islands)

    [row] = await _rows(setup, "grading")
    assert row.pipeline_id is not None
    runs_on = acme.fake.ci.pipelines[PipelineId(row.pipeline_id)].run.runs_on
    assert runs_on == ("mem-1gb", "cores-1", "gpu-1", "gpu-mem-2gb", "cuda-13", "ours")
    # Its packages were solved for CUDA 13, under the larger cap.
    assert acme.fake.packages.caps[-1] == 8 * 1024**3


async def test_a_grading_that_uses_a_gpu_is_refused_where_no_machine_has_one(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme, workflow_files=GPU_FILES)

    await _submit(setup, acme, islands)

    row, retry = await _rows(setup, "grading")
    assert (retry.automatic, retry.status) == (True, GradingStatus.QUEUED)
    assert (row.status, row.error) == (
        GradingStatus.SYSTEM_ERROR,
        "No machine this contest grades on has mem-1gb, cores-1, gpu-1, gpu-mem-2gb, cuda-13.",
    )


async def test_a_contest_on_its_orgs_machines_refuses_a_grading_while_it_has_none(
    setup: Setup, acme: Acme, spring: str
) -> None:
    acme.fake.ci.machine(ACME, labels_of(FAKE_SPEC, org_label(ACME)))
    islands = await _checked(setup, acme, contest=LIVE + "machines: theirs\n")
    acme.fake.ci.runners.clear()

    await _submit(setup, acme, islands)

    row, retry = await _rows(setup, "grading")
    assert (retry.automatic, retry.status) == (True, GradingStatus.QUEUED)
    assert (row.status, row.error) == (
        GradingStatus.SYSTEM_ERROR,
        "No machine this contest grades on has mem-1gb, cores-1.",
    )


@pytest.mark.parametrize("why", ["out of date", "offline"])
async def test_a_grading_waits_for_a_machine_that_is_out_of_date_or_offline(
    setup: Setup, acme: Acme, spring: str, why: str
) -> None:
    labels = [*labels_of(FAKE_SPEC, org_label(ACME)), STANDARD]
    old = [labels[-2], STANDARD, OUTDATED]
    acme.fake.ci.machine(ACME, old if why == "out of date" else labels, online=why == "out of date")

    islands = await _checked(setup, acme, contest=LIVE + "machines: theirs\n")
    await _submit(setup, acme, islands)

    [row] = await _rows(setup, "grading")
    assert (row.status, row.error) == (GradingStatus.DISPATCHED, None)
    assert row.pipeline_id is not None
    assert acme.fake.ci.pipelines[PipelineId(row.pipeline_id)].run.runs_on == (
        "mem-1gb",
        "cores-1",
        "org-acme",
    )
    published = await _save(setup, acme, islands.task, {"statement.md": b"Count them.\n"})
    assert not any("no machine" in note for note in published.notes)


async def test_a_save_no_machine_holds_is_published_with_a_warning(
    setup: Setup, acme: Acme, spring: str
) -> None:
    """Which machines exist is no part of a task's check: the save
    publishes and says which pipelines nothing can run, and their runs are
    refused when they start."""
    acme.fake.ci.runners.clear()

    islands = await _islands(setup, acme, contest=LIVE)

    published = await _save(setup, acme, islands.task, {"statement.md": b"Count every island.\n"})
    assert published.notes[:2] == (
        "The steps done at the save ask for mem-1gb, cores-1, and no machine this contest "
        "grades on has that now, so they are refused when they start until one does.",
        "The steps of a grading ask for mem-1gb, cores-1, and no machine this contest grades "
        "on has that now, so they are refused when they start until one does.",
    )
    [save, *_] = await _rows(setup, "save")
    assert save.status == GradingStatus.SYSTEM_ERROR
    assert save.error == "No machine this contest grades on has mem-1gb, cores-1."


# Checks


CHECKS = """\
checks:
  - submit: {code: checks/good}
    expect: {total: 100}
  - submit: {code: checks/empty}
    expect: {total: 0}
  - submit: {code: checks/slow}
    expect: {st1: 1, st2: 0}
"""
CHECK_FILES = {
    "checks/good/main.cpp": b"int main() {}\n",
    "checks/empty/main.cpp": b"int main() { return 0; }\n",
    "checks/slow/main.cpp": b"int main() { for (;;); }\n",
}
EVERY = (R1, R2, R3, R4)


def _tagged(write: Any, tag: bytes) -> Any:
    """`write`, each file it writes but `outputs.json` ending in `tag`."""

    def tagged(job: dict[str, Any]) -> dict[str, bytes]:
        written: dict[str, bytes] = write(job)
        return {path: content + tag * (path != "outputs.json") for path, content in written.items()}

    return tagged


async def _checks_run(
    setup: Setup,
    acme: Acme,
    save: uuid.UUID,
    wrong: Collection[str] = (),
) -> dict[str, dict[str, Any]]:
    """A save row's build of the checker, which no save reuses, and
    its three checks' copies run as a machine would: the good one right on
    every run but those `wrong` names, the empty one wrong on every run,
    and the slow one out of time on R4; each step's job. Each check's
    steps write files of their own."""
    jobs = {"build-compare": await _step(setup, acme, save, "save", "build-compare", _built())}
    compare = {
        1: _batch(score=True, wrong=wrong),
        2: _batch(score=True, wrong=EVERY),
        3: _batch(score=True),
    }
    solution = {1: _batch(), 2: _batch(), 3: _batch({R4: "time_limit"})}
    for index in (1, 2, 3):
        name = f"c{index}-"
        tag = name.encode()
        for step, write in (
            ("solution", solution[index]),
            ("compare", compare[index]),
        ):
            jobs[f"{name}{step}"] = await _step(
                setup, acme, save, "save", f"{name}{step}", _tagged(write, tag)
            )
    return jobs


async def test_a_saves_checks_are_graded_by_its_pipeline_and_each_gets_what_it_expects(
    setup: Setup, acme: Acme, spring: str
) -> None:
    text = TASKS["islands"][0] + CHECKS
    islands = await _islands(setup, acme, text=text, contest=LIVE, files=CHECK_FILES)
    [save] = await _rows(setup, "save")

    jobs = await _checks_run(setup, acme, save.id)
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()

    assert _runs(jobs["c3-compare"]) == [R1, R2, R3]
    row = await _row(setup, save.id)
    assert row.status == GradingStatus.DONE and row.result is not None
    assert [(each["passed"], each["failing"]) for each in row.result["checks"]] == [
        (True, []),
        (True, []),
        (True, []),
    ]
    # A check that passed keeps none of its runs in the save's result.
    assert [each["runs"] for each in row.result["checks"]] == [[], [], []]
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == islands.publication


def _always_refuses(*_: object) -> list[Problem]:
    return [Problem(path=("scoring",), message="A policy made since.")]


def _reads_later(*_: object) -> list[tuple[Path, str]]:
    return [(("always",), "A policy made since.")]


@dataclass(frozen=True)
class Live:
    """A task that is live when a rule gets stricter. `given` is what its
    contestant submits: a value, or none for a file in each of `parts`."""

    text: str = TASKS["islands"][0] + CHECKS
    files: Mapping[str, bytes] = field(default_factory=lambda: CHECK_FILES)
    workflow_files: Mapping[str, bytes] | None = None
    given: Mapping[str, str | None] = field(
        default_factory=lambda: {"code": None, "language": "python"}
    )
    parts: int = 0


ENVIRONMENT = "environment:\n  python:\n    packages: [numpy]\n"
PACKAGED = Live(TASKS["islands"][0] + ENVIRONMENT, {})
OWN_PACKAGES = Live(
    workflow_files=_workflow_files(
        {
            **_CLASSIC_FILES,
            "request.yaml": _CLASSIC_FILES["request.yaml"] + ENVIRONMENT.encode(),
        }
    )
)
UNSIZED = Live(TASKS["islands"][0].replace(", max_size: 1MB", "") + CHECKS)
COMPILED = Live(LOG_SHOWN, {})
NAMED_PARTS = Live(
    TITLED.replace("acme/tour@v1", "unicon/islands@v1"),
    TASKS["tour"][2],
    TASKS["tour"][1],
    {"route": None},
    parts=2,
)
JUDGE = Live(
    JUDGED_TASK.replace("acme/game@v1", "unicon/islands@v1").replace("always", "after_deadline"),
    {"judge/judge.py": b"print(1)\n", "judge/program.yaml": JUDGE_MANIFEST},
    _workflow_files({"request.yaml": JUDGED.encode()}),
    {"code": None},
)


@pytest.mark.parametrize(
    ("live", "rule", "stricter", "at"),
    [
        (Live(), "run_plan.planner.WALL_CEILING", timedelta(minutes=1), ("inputs", "time_limit")),
        (Live(), "run_plan.plan.WALL_CEILING", timedelta(minutes=1), ("checks",)),
        (Live(), "run_plan.plan.CHECKS_ROOM", 0, ("checks",)),
        (UNSIZED, "run_plan.plan.DEFAULT_MAX_SIZE", 1, ("checks", 0, "submit", "code")),
        (Live(), "run_plan.planner._Planner.refusals", _always_refuses, ("scoring",)),
        (Live(), "run_task.binder.MOST_RUNS", 1, ("runs",)),
        (Live(), "run_task.task_check.read_later", _reads_later, ("scoring", "show", "always")),
        (
            COMPILED,
            "run_task.binder._compiled_later",
            lambda *_: "A policy made since.",
            ("scoring", "show", "always", "outputs", 1),
        ),
        (
            JUDGE,
            "run_task.binder._Binder._wall",
            lambda *_: (1, "judge_time_limit"),
            ("inputs", "judge_time_limit"),
        ),
        (JUDGE, "run_workflow._Checker._wall", lambda *_: WallLimit(1, None), ("workflow",)),
        (
            JUDGE,
            "run_workflow._Checker._wall",
            lambda *_: WallLimit("time_limit", None),
            ("workflow",),
        ),
        (PACKAGED, "environment.MOST_PACKAGES", 0, ("environment", "python", "packages")),
        (OWN_PACKAGES, "environment.MOST_PACKAGES", 0, ("workflow",)),
        (
            Live(),
            "definitions.parsing.FILE_CEILING",
            1,
            ("inputs", "code", "contestant", "max_size"),
        ),
        (
            NAMED_PARTS,
            "definitions.parsing.FILE_CEILING",
            1,
            ("inputs", "route", "contestant", "parts", 1, "max_size"),
        ),
        (
            NAMED_PARTS,
            "definitions.parsing.TITLE_MOST",
            8,
            ("inputs", "route", "contestant", "parts", 0),
        ),
        (Live(), "ci_files.facts.VALUE_MAX", 10, ("runs",)),
    ],
)
async def test_a_stricter_rule_refuses_a_live_task_at_its_next_save_and_never_when_it_is_graded(
    setup: Setup,
    acme: Acme,
    spring: str,
    monkeypatch: pytest.MonkeyPatch,
    live: Live,
    rule: str,
    stricter: object,
    at: tuple[str | int, ...],
) -> None:
    islands = await _islands(
        setup,
        acme,
        text=live.text,
        contest=LIVE,
        files=live.files,
        workflow_files=live.workflow_files,
    )
    await checked(setup, islands.task)
    monkeypatch.setattr(f"unicon.domain.{rule}", stricter)
    # As after a restart: the plan is made again from the publication.
    setup._memo._kept.clear()

    await register_contestant(setup, SPRING, 8)
    bob = await signed_in(setup, acme.fake, 8)

    async def given(name: str) -> SubmittedInput:
        made = await upload(setup, acme.fake, bob, islands.task, CODE, input=name)
        return SubmittedInput(uploads=(made.id,))

    inputs = {
        name: SubmittedInput(value=value)
        if value is not None
        else SubmittedInput(parts={n: await given(name) for n in range(1, live.parts + 1)})
        if live.parts
        else await given(name)
        for name, value in live.given.items()
    }
    await submissions.submit(
        setup, await reached(setup, bob, islands.task), inputs, idempotency_key=uuid.uuid4().hex
    )
    await setup.settle()

    [row] = await _rows(setup, "grading")
    assert (row.status, row.error) == (GradingStatus.DISPATCHED, None)
    head = await acme.fake.content.list_files(PLATFORM, islands.task)
    edit = Edit(b"Count them all.\n", head.tokens["statement.md"])
    saved = await save_task(setup, acme.ada, islands.task, {"statement.md": edit})
    assert isinstance(saved, Draft)
    assert at in [problem["path"] for problem in saved.errors], saved.errors


async def test_a_check_that_does_not_get_what_it_expects_refuses_its_save_saying_why(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    text = TASKS["islands"][0] + CHECKS
    saved = await _save(setup, acme, islands.task, {"task.yaml": text.encode(), **CHECK_FILES})
    assert saved.check == "checking"
    _, save = await _rows(setup, "save")
    told: list[Nudge] = []
    nudge = Context.nudge

    def heard(ctx: Context, made: Nudge) -> None:
        told.append(made)
        nudge(ctx, made)

    monkeypatch.setattr(Context, "nudge", heard)

    await _checks_run(setup, acme, save.id, wrong={R4})
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()
    [checks] = [each for each in told if each.kind is NudgeKind.CHECKS]
    assert checks.id == save.publication_id and checks.contestant is None

    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == islands.publication
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    listed = await tasks.list_publications(setup, manager, islands.task)
    assert [each.check for each in listed] == [None, "refused"]
    [failed] = listed[1].failed_checks
    assert (failed.index, failed.failing) == (1, ("total is 40, not 100.",))
    assert [(run.id, run.state, run.reports["score"]) for run in failed.runs][-1] == (R4, None, 0)
    # Each outcome comes with the colour the publication's plan lists.
    assert failed.runs[-1].outcomes["verdict"] == {"word": "wrong_answer", "colour": "red"}
    assert failed.steps == {"solution": "finished", "compare": "finished"}
    assert failed.error is None
    state = await tasks.state(setup, manager, islands.task)
    assert state.latest is not None and state.latest.failed_checks == listed[1].failed_checks


async def test_each_end_of_a_save_row_nudges_the_tasks_organisers(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A save row that ends done, with a system error, or cancelled by a
    later save each tells the task's organisers once, naming the
    publication. A contestant is not told, and a grading row's end is not
    this nudge. A save whose checks refuse it ends done, and that path
    sends the same nudge."""
    islands = await _checked(setup, acme)
    text = TASKS["islands"][0] + CHECKS
    await _save(setup, acme, islands.task, {"task.yaml": text.encode(), **CHECK_FILES})
    _, save = await _rows(setup, "save")
    told: list[Nudge] = []
    nudge = Context.nudge

    def heard(ctx: Context, made: Nudge) -> None:
        told.append(made)
        nudge(ctx, made)

    monkeypatch.setattr(Context, "nudge", heard)

    async def ended(status: GradingStatus) -> Nudge:
        told.clear()
        async with setup.unit_of_work() as ctx:
            row = await ctx.db.scalar(select(Grading).where(Grading.id == save.id))
            assert row is not None
            finish(ctx, row, status)
        checks = [each for each in told if each.kind is NudgeKind.CHECKS]
        assert len(checks) == 1
        return checks[0]

    done = await ended(GradingStatus.DONE)
    faulted = await ended(GradingStatus.SYSTEM_ERROR)
    told.clear()
    async with setup.unit_of_work() as ctx:
        row = await ctx.db.scalar(select(Grading).where(Grading.id == save.id))
        assert row is not None
        await stop(ctx, row)
    [cancelled] = [each for each in told if each.kind is NudgeKind.CHECKS]
    for each in (done, faulted, cancelled):
        assert each.id == save.publication_id
        assert (each.user, each.contestant, each.contest) == (None, None, None)
        assert each.scope == task_scope(islands.task)
    organiser = Audience(7, (RoleGrant(task_scope(islands.task), Role.OBSERVER),), frozenset())
    member = Audience(8, (), frozenset({SPRING}), frozenset({"someone"}))
    elsewhere = Audience(
        9, (RoleGrant(Scope("acme", "spring", "other"), Role.OBSERVER),), frozenset()
    )
    assert hears(organiser, done)
    assert not hears(member, done)
    assert not hears(elsewhere, done)

    await _submit(setup, acme, islands)
    [graded] = await _rows(setup, "grading")
    told.clear()
    async with setup.unit_of_work() as ctx:
        row = await ctx.db.scalar(select(Grading).where(Grading.id == graded.id))
        assert row is not None
        finish(ctx, row, GradingStatus.DONE)
    assert [each for each in told if each.kind is NudgeKind.CHECKS] == []


async def test_a_check_that_faults_ends_the_save_row_a_system_error_and_it_is_tried_again(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    text = TASKS["islands"][0] + CHECKS
    islands = await _islands(setup, acme, text=text, contest=LIVE, files=CHECK_FILES)
    [save] = await _rows(setup, "save")
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    for step, write in (
        ("c1-solution", _batch()),
        ("c1-compare", _batch(score=True)),
        ("c2-solution", lambda job: {"outputs.json": b"{"}),
    ):
        await _step(setup, acme, save.id, "save", step, _tagged(write, step[:3].encode()))

    assert await _report(setup, save.id, "save") is GradingStatus.SYSTEM_ERROR
    await setup.settle()
    row = await _row(setup, save.id)
    assert row.error is not None and row.error.startswith("Check 2: ")
    assert row.result is not None
    assert row.result["checks"][1]["failing"][0].startswith("Its grading faulted: ")
    # The row is tried again, every step run again, and once its
    # checks pass the save takes over.
    await retried(setup, clock)
    [_, again] = await _rows(setup, "save")
    assert again.attempt == 2
    await _step(setup, acme, again.id, "save", "build-compare", _built())
    for step, write in (
        ("c1-solution", _batch()),
        ("c1-compare", _batch(score=True)),
        ("c2-solution", _batch()),
        ("c2-compare", _batch(score=True, wrong=EVERY)),
        ("c3-solution", _batch({R4: "time_limit"})),
        ("c3-compare", _batch(score=True)),
    ):
        await _step(setup, acme, again.id, "save", step, _tagged(write, step[:3].encode()))
    assert await _report(setup, again.id, "save") is GradingStatus.DONE
    await setup.settle()
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == islands.publication


async def test_checks_at_a_publication_whose_settings_do_not_read_fail_saying_so(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands = await _checked(setup, acme)
    text = TASKS["islands"][0] + CHECKS
    await _save(setup, acme, islands.task, {"task.yaml": text.encode(), **CHECK_FILES})
    _, save = await _rows(setup, "save")

    async def unread(*args: Any) -> None:
        return None

    await _checks_run(setup, acme, save.id)
    monkeypatch.setattr(task_files, "definition_at", unread)
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()

    row = await _row(setup, save.id)
    assert row.result is not None
    assert [(each["passed"], each["failing"]) for each in row.result["checks"]] == [
        (False, [concluding.CHECKS_UNREAD])
    ] * 3
    monkeypatch.undo()
    async with setup.unit_of_work() as ctx:
        current = await contestant_view.task(ctx, islands.task)
    assert current is not None and current.publication.id == islands.publication


# A task's regrade summary


RUNS = {
    R1: {"input": "samples/1.in", "answer": "samples/1.ans"},
    R2: {"input": "samples/2.in", "answer": "samples/2.ans"},
    R3: {"input": "tests/3.in", "answer": "tests/3.ans"},
    R4: {"input": "tests/4.in", "answer": "tests/4.ans"},
}


def _result(scores: Mapping[str, int | None], compiled: str = "finished") -> dict[str, Any]:
    """A result version 6 holding a run for each of `scores`, with its
    score, none when it did not get one, and the outcome solution gave
    once for its batch."""
    return {
        "schema_version": 6,
        "once": {"reports": {}, "outcomes": {}, "texts": {}, "steps": {"solution": compiled}},
        "runs": [
            {
                "id": run,
                "key": RUNS[run],
                "texts": {},
                "reports": {} if score is None else {"score": score, "time_ms": 12},
            }
            for run, score in scores.items()
        ],
        "error": None,
        "run_log": None,
    }


ALL_RIGHT = _result(dict.fromkeys(RUNS, 1))
ONE_WRONG = _result({**dict.fromkeys(RUNS, 1), R4: 0})
"""Every run right but R4."""


async def _ended(setup: Setup, row: Grading, result: dict[str, Any]) -> None:
    """The row `row` ended `done` with `result`."""
    async with setup.unit_of_work() as ctx:
        found = await ctx.db.get(Grading, row.id)
        assert found is not None
        found.status, found.result, found.finished_at = GradingStatus.DONE, result, ctx.now


GRADEBOOK = LIVE + (
    "leaderboards:\n"
    "  gradebook:\n"
    "    title: Gradebook\n"
    "    columns:\n"
    "      picked: {block: latest, from: {results: islands}}\n"
    "      st2: {block: otherwise, of: [{value: [{column: picked}, st2]}, 0]}\n"
    "      total: {block: otherwise, of: [{value: [{column: picked}, total]}, 0]}\n"
    "    sort: [{total: desc}]\n"
    "    display: [st2, total]\n"
)
"""The running contest with an organiser's leaderboard reading islands' latest
submission, ranked by its total."""


async def _regraded(
    setup: Setup, acme: Acme, count: int, contest: str = LIVE
) -> tuple[Islands, uuid.UUID, list[Grading]]:
    """islands with `count` submissions each graded every run right, then
    rejudged; the regrade and its rows, still to run."""
    islands = await _checked(setup, acme, contest=contest)
    for user in range(20, 20 + count):
        acme.fake.add_user(user, f"contestant{user}")
        await _submit(setup, acme, islands, user=user)
    for row in await _rows(setup, "grading"):
        await _ended(setup, row, ALL_RIGHT)
    manager = await organiser(setup, acme.fake, 7, ISLANDS, Role.MANAGER)
    rejudged = await grading.rejudge(setup, manager, islands.task)
    assert rejudged.regrade is not None and rejudged.queued == count
    async with setup.unit_of_work() as ctx:
        rows = list(
            await ctx.db.scalars(
                select(Grading)
                .join(Grading.submission)
                .where(Grading.regrade_id == rejudged.regrade)
                .order_by(Grading.queued_at, SubmissionRow.number, Grading.id)
            )
        )
    return islands, rejudged.regrade, rows


async def _observer(setup: Setup, acme: Acme) -> Any:
    """A session of an observer of the contest."""
    await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)
    return await signed_in(setup, acme.fake, 7)


async def test_organisers_read_every_row_of_an_organisers_leaderboard_and_nobody_else_reads_it(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme, contest=GRADEBOOK)
    contestant = await _submit(setup, acme, islands)
    acme.fake.add_user(9, "carol")
    await _submit(setup, acme, islands, user=9)
    first, waiting = await _rows(setup, "grading")
    await _ended(setup, first, ALL_RIGHT)
    observer = await _observer(setup, acme)

    [leaderboard] = await leaderboards.seen(setup, observer, SPRING)

    # A leaderboard with no audience is the organisers', so a contestant and a visitor
    # read none.
    assert await leaderboards.seen(setup, contestant, SPRING) == ()
    assert await leaderboards.seen(setup, None, SPRING) == ()
    assert (leaderboard.key, leaderboard.title, leaderboard.audience.who) == (
        "gradebook",
        "Gradebook",
        "organisers",
    )
    graded, grading = leaderboard.rows
    assert (graded.place, grading.place) == (1, 2)
    assert [(cell.column, cell.number) for cell in graded.cells] == [
        ("st2", Fraction(1)),
        ("total", Fraction(100)),
    ]
    assert graded.cells[1].counted == (Counted("islands", first.submission.number),)
    # A submission still grading is left out as waiting, so its row has
    # no total yet and otherwise gives 0.
    assert [(cell.column, cell.number) for cell in grading.cells] == [
        ("st2", Fraction(0)),
        ("total", Fraction(0)),
    ]
    assert grading.cells[1].waiting == (Counted("islands", waiting.submission.number),)


async def test_a_read_of_a_leaderboard_starts_no_retry_of_a_failure_and_the_sweep_does(
    setup: Setup, acme: Acme, spring: str
) -> None:
    contest = GRADEBOOK.replace("    title: Gradebook\n", "    audience: {who: everyone}\n")
    islands = await _checked(setup, acme, contest=contest)
    contestant = await _submit(setup, acme, islands)
    [first] = await _rows(setup, "grading")
    async with setup.unit_of_work() as ctx:
        row = await ctx.db.get(Grading, first.id)
        assert row is not None
        assert row.pipeline_id is not None
        acme.fake.ci.end(PipelineId(row.pipeline_id), "failure")

    # A read only reads: a visitor's, a contestant's or organisers'.
    assert len(await leaderboards.seen(setup, None, SPRING)) == 1
    assert len(await leaderboards.seen(setup, contestant, SPRING)) == 1
    await leaderboards.seen(setup, await _observer(setup, acme), SPRING)
    await setup.settle()
    assert [(row.attempt, row.automatic) for row in await _rows(setup, "grading")] == [(1, False)]
    await grading.sweep(setup)
    await setup.settle()

    assert [(row.attempt, row.automatic) for row in await _rows(setup, "grading")] == [
        (1, False),
        (2, True),
    ]


async def test_organisers_read_a_rows_earlier_result_while_its_newest_submission_grades(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    islands = await _checked(setup, acme, contest=GRADEBOOK)
    session = await _submit(setup, acme, islands)
    [first] = await _rows(setup, "grading")
    await _ended(setup, first, ALL_RIGHT)
    clock.advance(timedelta(minutes=1))
    made = await upload(setup, acme.fake, session, islands.task, CODE, input="code")
    await submissions.submit(
        setup,
        await reached(setup, session, islands.task),
        {"code": SubmittedInput(uploads=(made.id,)), "language": SubmittedInput(value="python")},
        idempotency_key=uuid.uuid4().hex,
    )
    await setup.settle()

    [leaderboard] = await leaderboards.seen(setup, await _observer(setup, acme), SPRING)

    # The latest submission's st2 and total still wait, so the pick passes
    # over it to the one before, and says it is waiting.
    [row] = leaderboard.rows
    assert [(cell.column, cell.number) for cell in row.cells] == [
        ("st2", Fraction(1)),
        ("total", Fraction(100)),
    ]
    assert row.cells[1].counted == (Counted("islands", 1),)
    assert row.cells[1].waiting == (Counted("islands", 2),)


async def test_a_manager_or_observer_of_the_task_alone_reads_no_leaderboard(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme, contest=GRADEBOOK)
    await _submit(setup, acme, islands)

    for user, role in ((11, Role.MANAGER), (12, Role.OBSERVER)):
        acme.fake.add_user(user, f"organiser{user}")
        await acme.fake.orgs.grant_role(user, ISLANDS, role)
        session = await signed_in(setup, acme.fake, user)
        # A leaderboard reads other tasks, so a role at one task reads none.
        assert await leaderboards.seen(setup, session, SPRING) == ()
        assert await leaderboards.seen(setup, session, SPRING, "gradebook") == ()


def _task_only(acme: Acme, role: Role) -> Any:
    """Someone holding `role` at islands and nothing else."""
    return Organiser(
        user=User(id=9, username="eve"),
        grants=(RoleGrant(ISLANDS, role),),
        scope=ISLANDS,
        role=role,
        identity=acme.ada.identity,
    )


async def test_a_regrade_lists_each_submission_whose_values_it_changed_old_to_new(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands, regrade, rows = await _regraded(setup, acme, 5, GRADEBOOK)
    for index, row in enumerate(rows):
        await _ended(setup, row, ONE_WRONG if index < 4 else ALL_RIGHT)

    summary = await regrades.run_summary(setup, acme.ada, islands.task, regrade)

    assert (summary.total, summary.running, summary.failed) == (5, 0, 0)
    assert len(summary.changed) == 4
    assert {each.grading for each in summary.changed} == {row.id for row in rows[:4]}
    # Each is its contestant's first submission, told apart by whose it is.
    assert {each.number for each in summary.changed} == {1}
    changed_rows = {(each.owner, each.name) for each in summary.changed}
    for each in summary.changed:
        assert each.values == (
            ValueChange("st2", Fraction(1), Fraction(0)),
            ValueChange("total", Fraction(100), Fraction(40)),
        )
    # The contest's manager reads every row of the leaderboard reading islands,
    # its places and cells before and after.
    assert summary.leaderboards is not None
    [leaderboard] = summary.leaderboards
    assert (leaderboard.leaderboard, leaderboard.title, leaderboard.sort) == (
        "gradebook",
        "Gradebook",
        (("total", "desc"),),
    )
    assert [header.name for header in leaderboard.headers] == ["st2", "total"]
    # Every row tied first before; after, the one whose st2 held leads
    # and the 4 tie second, listed by name.
    assert [(row.place_before, row.place_after) for row in leaderboard.rows] == [(1, 1)] + [
        (1, 2)
    ] * 4
    dropped = [row.name for row in leaderboard.rows[1:]]
    assert dropped == sorted(dropped) and len(set(dropped)) == 4
    assert changed_rows == {(row.owner, row.name) for row in leaderboard.rows[1:]}
    for dropped_row in leaderboard.rows[1:]:
        assert [(cell.column, cell.before, cell.after) for cell in dropped_row.cells] == [
            ("st2", Fraction(1), Fraction(0)),
            ("total", Fraction(100), Fraction(40)),
        ]
    assert [cell.changed for cell in leaderboard.rows[0].cells] == [False, False]


async def test_the_leaderboard_diff_reads_the_result_before_while_a_regrade_runs_or_was_cancelled(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands, regrade, rows = await _regraded(setup, acme, 3, GRADEBOOK)
    # One regrade attempt done unchanged, one still queued, one cancelled.
    await _ended(setup, rows[0], ALL_RIGHT)
    async with setup.unit_of_work() as ctx:
        cancelled = await ctx.db.get(Grading, rows[2].id)
        assert cancelled is not None
        cancelled.status = GradingStatus.CANCELLED

    summary = await regrades.run_summary(setup, acme.ada, islands.task, regrade)
    [leaderboard] = await leaderboards.seen(setup, await _observer(setup, acme), SPRING)

    assert (summary.running, summary.failed, summary.changed) == (1, 1, ())
    assert summary.leaderboards is not None
    [diff] = summary.leaderboards
    # Each row reads as the live leaderboard does: the result from before counts
    # until the regrade's own attempt finishes with one, so nothing drops.
    live = {
        row.owner: [(cell.column, cell.number) for cell in row.cells] for row in leaderboard.rows
    }
    for row in diff.rows:
        assert [(cell.column, cell.after) for cell in row.cells] == live[row.owner]
        assert [(cell.column, cell.before, cell.after) for cell in row.cells] == [
            ("st2", Fraction(1), Fraction(1)),
            ("total", Fraction(100), Fraction(100)),
        ]
        assert (row.place_before, row.place_after) == (1, 1)
        assert all(cell.waiting == () for cell in row.cells)
    # The row the regrade is still grading says so; the cancelled one is
    # done with.
    assert [row.regrading for row in diff.rows if row.regrading] == [
        (Counted("islands", rows[1].submission.number),)
    ]


MIRRORED = GRADEBOOK + (
    "  mirror:\n"
    "    title: Mirror\n"
    "    columns:\n"
    "      total: {column: [gradebook, total]}\n"
    "    sort: [{total: desc}]\n"
    "    display: [total]\n"
)
"""The gradebook, and a leaderboard reading islands only through its total."""


async def test_the_leaderboard_diff_covers_a_leaderboard_reading_the_task_through_another_alone(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    islands, regrade, rows = await _regraded(setup, acme, 2, MIRRORED)
    await _ended(setup, rows[0], ONE_WRONG)
    await _ended(setup, rows[1], ALL_RIGHT)
    # A submission made after the regrade began has no result that counted
    # then, nor one of the regrade's, so it is on neither side.
    clock.advance(timedelta(minutes=1))
    acme.fake.add_user(30, "contestant30")
    await _submit(setup, acme, islands, user=30)
    newest = (await _rows(setup, "grading"))[-1]
    await _ended(setup, newest, ALL_RIGHT)

    summary = await regrades.run_summary(setup, acme.ada, islands.task, regrade)

    assert summary.leaderboards is not None
    assert [each.leaderboard for each in summary.leaderboards] == ["gradebook", "mirror"]
    mirror = summary.leaderboards[1]
    assert [
        (row.name, row.place_before, row.place_after, row.cells[0].before, row.cells[0].after)
        for row in mirror.rows
    ] == [
        (mirror.rows[0].name, 1, 1, Fraction(100), Fraction(100)),
        (mirror.rows[1].name, 1, 2, Fraction(100), Fraction(40)),
        ("contestant30", 3, 3, Fraction(0), Fraction(0)),
    ]


def test_a_regrades_sides_read_the_attempts_that_counted_when_it_began_and_its_own() -> None:
    began = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)
    regrade, other = uuid.uuid4(), uuid.uuid4()

    def attempt(number: int, queued: datetime, of: uuid.UUID | None = None) -> Grading:
        return Grading(attempt=number, queued_at=queued, regrade_id=of)

    earlier = attempt(1, began - timedelta(hours=1))
    own = attempt(2, began, regrade)
    later = attempt(3, began + timedelta(minutes=5), other)
    newcomer = attempt(1, began + timedelta(minutes=1))
    task: Any = None
    before, after = leaderboards.regrade_sides(
        regrade, began, TaskId("acme/spring/islands"), task, task
    )

    assert before.attempts([earlier, own, later]) == [earlier]
    assert after.attempts([earlier, own, later]) == [earlier, own]
    # One made after the regrade began is on neither side.
    assert before.attempts([newcomer]) == after.attempts([newcomer]) == []


async def test_a_regrade_whose_earlier_publication_no_longer_reads_gives_leaderboards_unread(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands, regrade, [row] = await _regraded(setup, acme, 1, GRADEBOOK)
    await _ended(setup, row, ONE_WRONG)
    as_of = regrades._as_of
    calls: list[str] = []

    async def unread(ctx: Context, current: Any, publication: Any) -> Any:
        # The first read is of the publication the results counted under.
        calls.append(publication)
        return None if len(calls) == 1 else await as_of(ctx, current, publication)

    monkeypatch.setattr(regrades, "_as_of", unread)

    summary = await regrades.run_summary(setup, acme.ada, islands.task, regrade)

    assert summary.unread == 1
    # The leaderboard is not worked out under the new scoring and called the
    # leaderboard before: it says it cannot be compared, as the summary does.
    assert summary.leaderboards is not None
    [leaderboard] = summary.leaderboards
    assert (leaderboard.leaderboard, leaderboard.title, leaderboard.unread, leaderboard.rows) == (
        "gradebook",
        "Gradebook",
        True,
        (),
    )


async def test_a_regrade_that_makes_a_submission_fail_to_compile_lists_its_values(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands, regrade, [row, _] = await _regraded(setup, acme, 2)
    await _ended(setup, row, _result(dict.fromkeys(RUNS), "compile_error"))

    summary = await regrades.run_summary(setup, acme.ada, islands.task, regrade)

    assert (summary.total, summary.running) == (2, 1)
    [changed] = summary.changed
    assert changed.grading == row.id
    assert ValueChange("total", Fraction(100), Fraction(0)) in changed.values


async def test_a_regrade_counts_what_it_cannot_compare_and_lists_a_bounded_few(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    islands, regrade, rows = await _regraded(setup, acme, 4)
    for row in rows:
        await _ended(setup, row, ONE_WRONG)
    monkeypatch.setattr(regrades, "CHANGED_SHOWN", 3)

    bounded = await regrades.run_summary(setup, acme.ada, islands.task, regrade)
    as_of = regrades._as_of
    calls: list[str] = []

    async def unread(ctx: Context, current: Any, publication: Any) -> Any:
        # The first read is of the publication the results counted under.
        calls.append(publication)
        return None if len(calls) == 1 else await as_of(ctx, current, publication)

    monkeypatch.setattr(regrades, "_as_of", unread)
    unreadable = await regrades.run_summary(setup, acme.ada, islands.task, regrade)

    assert [each.grading for each in bounded.changed] == [row.id for row in rows[:3]]
    assert (bounded.more_changed, bounded.unread) == (1, 0)
    # Results that counted under a publication that no longer reads are
    # counted, never listed as changing every value.
    assert (unreadable.unread, unreadable.changed, unreadable.more_changed) == (4, (), 0)


async def test_a_task_manager_reads_its_regrades_values_and_an_observer_is_refused(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands, regrade, [row] = await _regraded(setup, acme, 1, GRADEBOOK)
    await _ended(setup, row, ONE_WRONG)

    summary = await regrades.run_summary(
        setup, _task_only(acme, Role.MANAGER), islands.task, regrade
    )

    assert len(summary.changed) == 1 and summary.leaderboards is None
    with pytest.raises(Forbidden):
        await regrades.run_summary(setup, _task_only(acme, Role.OBSERVER), islands.task, regrade)
    with pytest.raises(NotFound):
        await regrades.run_summary(setup, acme.ada, islands.task, uuid.uuid4())
    # A regrade of another task is not found at this one.
    with pytest.raises(NotFound):
        await regrades.run_summary(setup, acme.ada, TaskId("acme/spring/other"), regrade)


async def test_a_save_moving_the_pin_asks_first_and_its_regrade_is_summed_up(
    setup: Setup, acme: Acme, spring: str
) -> None:
    islands = await _checked(setup, acme)
    await _submit(setup, acme, islands)
    [row] = await _rows(setup, "grading")
    await _ended(setup, row, ALL_RIGHT)
    text = await _v2(acme, islands)
    head = await acme.fake.content.list_files(PLATFORM, islands.task)
    edits = {"task.yaml": Edit(text.encode(), head.tokens.get("task.yaml"))}

    with pytest.raises(ConfirmationRequired) as asked:
        await save_task(setup, acme.ada, islands.task, edits)

    assert task_save.PIN_MOVED in asked.value.detail
    assert asked.value.extra["regrades"] == 1
    # Only the answer to the question that named the pin confirms it.
    for answer in (None, "another question's"):
        with pytest.raises(ConfirmationRequired):
            await save_task(setup, acme.ada, islands.task, edits, confirm=True, asked=answer)
    saved = await _save(setup, acme, islands.task, {"task.yaml": text.encode()})
    _, save = await _rows(setup, "save")
    await _step(setup, acme, save.id, "save", "build-compare", _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()
    async with setup.unit_of_work() as ctx:
        made = await ctx.db.scalar(select(Regrade).where(Regrade.task_id == islands.task))
    assert made is not None and made.publication_id == saved.publication
    summary = await regrades.run_summary(setup, acme.ada, islands.task, made.id)
    assert (summary.total, summary.running) == (1, 1)

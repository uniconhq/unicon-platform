"""What a grading ends as, worked out from what its steps gave before anything
is locked or written: its result, or why it has none.
"""

import copy
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from unicon.db.tables import Grading, StepOutput
from unicon.domain import exact_json
from unicon.domain.checks import keep_runs
from unicon.domain.contracts import violation
from unicon.domain.errors import Misconfigured
from unicon.domain.grading import GradingStatus
from unicon.domain.ids import TaskId
from unicon.domain.plan_basics import ERROR_LIMIT, RESULT_MAX
from unicon.domain.publication_record import Publication
from unicon.domain.run_plan import RunPlan
from unicon.domain.run_results import check_failing, compilers
from unicon.domain.step_artifact import ItemOutputs
from unicon.domain.step_data import (
    Faulted,
    Found,
    Item,
    holds,
    result_of,
    results_key,
    score_of,
    step_order,
    with_score,
)
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services.grading.read_artifacts import Read, plan_of, skipped_of
from unicon.services.publications import planning, task_files

log = get_logger(__name__)

CHECKS_UNREAD = "The task's settings or runs at this publication do not read."
UNREAD = "The grading's publication or submission does not read."
UNSCORED = "The score pipeline ended with no numbers."
NO_SCORE: Mapping[str, Any] = {"values": {}, "missing": {}, "error": None}


@dataclass(frozen=True, slots=True)
class Ending:
    """How a grading ends: `done` with its `result`, or, with `error`, as a
    system error. `outputs` are its steps' rows. `scores` are the scores that
    follow it: none for the grading's own, else a check's number, and a save
    row ends only once each of its checks is scored. One not `retried` waits
    for a manager."""

    error: str | None = None
    result: dict[str, Any] | None = None
    outputs: tuple[StepOutput, ...] = ()
    scores: tuple[int | None, ...] = ()
    retried: bool = True


async def conclude(ctx: Context, row: Grading, read: Read) -> Ending:
    """`Misconfigured` when what the row grades does not read."""
    pipeline = row.pipeline
    plan, publication = await plan_of(ctx, row)
    skipped = await skipped_of(ctx, row, plan)
    outputs = tuple(
        _output(ctx, row, step, item) for step, items in read.kept.items() for item in items
    )
    given = {(own.step, own.run): own for own in outputs}
    graded = {run.id for run in plan.runs} - skipped
    held = plan.held_runs()
    found: dict[Item, Found | Faulted] = {}
    for step in step_order(plan, pipeline):
        for run in [None] if plan.steps[step].once else sorted(graded & held.get(step, set())):
            if step in read.faults and holds(plan, pipeline, step, run):
                found[(step, run)] = Faulted(read.faults[step])
            elif (own := given.get((step, run))) is not None:
                found[(step, run)] = Found(str(own.id), own.outputs)
    if pipeline == "score":
        score = score_of(plan, found)
        error = score["error"]
        return Ending(None if error is None else str(error)[:ERROR_LIMIT], score, outputs)
    result = result_of(plan, pipeline, skipped, found)
    if pipeline == "save" and _checks_scored(plan, result):
        return Ending(
            result=result, outputs=outputs, scores=tuple(range(1, len(result["checks"]) + 1))
        )
    faulted = await _expect(ctx, row.task_id, plan, publication, result)
    scored = pipeline == "grading" and bool(plan.pipeline("score"))
    return _ending(result, faulted, outputs, scores=(None,) if scored else ())


async def conclude_scored(ctx: Context, save: Grading, scores: Iterable[Grading]) -> Ending:
    """A save row's end once each of its checks' `scores` has ended."""
    try:
        plan, publication = await plan_of(ctx, save)
    except Misconfigured:
        return Ending(UNREAD)
    result = copy.deepcopy(save.result)
    assert result is not None
    for each in scores:
        assert each.scored_check is not None
        index = each.scored_check - 1
        result["checks"][index] = with_score(
            result["checks"][index], each.result or NO_SCORE, _score_error(each)
        )
    faulted = await _expect(ctx, save.task_id, plan, publication, result)
    return _ending(result, faulted, ())


def _score_error(row: Grading) -> str | None:
    if row.status == GradingStatus.DONE:
        return None
    return str((row.result or NO_SCORE)["error"] or row.error or UNSCORED)


def _ending(
    result: dict[str, Any],
    faulted: str | None,
    outputs: tuple[StepOutput, ...],
    *,
    scores: tuple[int | None, ...] = (),
) -> Ending:
    problem = _result_problem(result)
    if problem is not None:
        return Ending(problem, None, outputs)
    if result["error"] is not None or faulted is not None:
        return Ending(str(result["error"] or faulted)[:ERROR_LIMIT], result, outputs)
    return Ending(None, result, outputs, scores)


def _checks_scored(plan: RunPlan, result: Mapping[str, Any]) -> bool:
    """Whether a save's checks are scored before it ends."""
    checks = result.get("checks") or []
    return (
        bool(plan.pipeline("score"))
        and bool(checks)
        and result["error"] is None
        and _result_problem(result) is None
        and all(entry["error"] is None for entry in checks)
    )


def _output(ctx: Context, row: Grading, step: str, item: ItemOutputs) -> StepOutput:
    return StepOutput(
        id=uuid.uuid4(),
        pipeline=row.pipeline,
        grading_id=row.id,
        step=step,
        run=item.run,
        outputs=item.outputs,
        files={
            path: {"object": results_key(row.id, step, path), "sha256": up.sha256, "size": up.size}
            for path, up in item.files.items()
        },
        measured_at=ctx.now,
    )


async def _expect(
    ctx: Context, task: TaskId, plan: RunPlan, publication: Publication, result: dict[str, Any]
) -> str | None:
    """Fill in whether each check of a save's `result` got what it expects.
    Returns the first fault of a check's steps, for the row to end on and be
    tried again. A publication whose settings or runs do not read fails
    every check."""
    entries: list[dict[str, Any]] = result.get("checks") or []
    if not entries:
        return None
    definition = await task_files.definition_at(ctx, task, publication.version)
    if definition is None:
        log.warning("concluding.checks_unread", publication=publication.id)
        for entry in entries:
            entry["failing"] = [CHECKS_UNREAD]
            entry.pop("missing", None)
            keep_runs(entry)
        return None
    runs = (await planning.published_at(ctx, task, publication.version)).task.runs
    columns = {name: entry.column() for name, entry in plan.reports.items()}
    faulted: str | None = None
    for index, entry in zip(plan.checks(), entries, strict=True):
        expect = definition.checks[index - 1].expect if index <= len(definition.checks) else {}
        if entry["error"] is not None:
            faulted = faulted or f"Check {index}: {entry['error']}"
            entry["failing"] = [f"Its grading faulted: {entry['error']}"[:ERROR_LIMIT]]
        elif not expect:
            entry["failing"] = [CHECKS_UNREAD]
        else:
            failing = check_failing(
                definition.scoring, runs, columns, compilers(plan), entry, expect
            )
            entry["passed"] = not failing
            entry["failing"] = failing
        # A check's result keeps no `missing`: its sentences say why.
        entry.pop("missing", None)
        keep_runs(entry)
    return faulted


def _result_problem(result: Mapping[str, Any]) -> str | None:
    size = len(exact_json.dumps(result).encode())
    if size > RESULT_MAX:
        return f"The result is {size} bytes, more than the {RESULT_MAX} a result may be."
    broken = violation(result, "result", "result_v6")
    if broken is not None:
        return f"The result does not match result.schema.json {broken}"[:ERROR_LIMIT]
    return None

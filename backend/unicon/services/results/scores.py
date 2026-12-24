"""Which attempt of a submission counts, and a task's values, worked out on
every read from its row and its score rows.

The latest attempt that finished with a result counts until a newer one
finishes with one, so a regrade under way, a system error and a manager's cancel
never take a result away.
"""

import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from typing import Any

from sqlalchemy import select

from unicon.db.tables import Grading
from unicon.db.tables.gradings import SCORE
from unicon.domain.definitions import ContestDefinition, Scoring
from unicon.domain.grading import GradingStatus
from unicon.domain.publication_record import Publication
from unicon.domain.release import Extension, due_of
from unicon.domain.run_plan import RunPlan
from unicon.domain.run_results import (
    Worked,
    facts_of,
    run_grading,
    worked_out,
)
from unicon.domain.sample import SECONDS, sample_marks, sample_result
from unicon.domain.step_data import unreported
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import grading
from unicon.services.publications import contestant_view
from unicon.services.publications.contestant_view import PublishedTask, RunsHeld
from unicon.services.results import entries

log = get_logger(__name__)

FINISHED_WITH_RESULT = (GradingStatus.DONE, GradingStatus.SYSTEM_ERROR)
"""Failed with the runs it gave, its faulted ones waiting for a manager."""


class State(StrEnum):
    """Where one submission stands by the attempt of it that counts; a
    delayed one, in `system_error`, is still `grading`.
    """

    GRADING = "grading"
    VOID = "void"
    CANDIDATE = "candidate"


@dataclass(frozen=True, slots=True)
class Usable:
    state: State
    row: Grading | None


def counted(rows: Sequence[Grading]) -> Grading:
    """The latest that finished with a result, or, while none has, the latest."""
    return grading.latest_with_result(rows) or max(rows, key=lambda row: row.attempt)


def usable(rows: Sequence[Grading]) -> Usable:
    row = counted(rows)
    if grading.has_result(row):
        return Usable(State.CANDIDATE, row)
    if row.status in (GradingStatus.CANCELLED, GradingStatus.OVER_LIMIT):
        return Usable(State.VOID, None)
    return Usable(State.GRADING, None)


@dataclass(frozen=True, slots=True)
class RunScored:
    """A task's grading worked out on read. `early`, from the shown runs
    alone, is what a contestant is served before the reveal, worked out only
    when called. `hidden` are the runs a value shown from the shown runs
    alone may not read.
    """

    held: RunsHeld
    whole: Worked
    early: Callable[[], Worked]
    self_reported: frozenset[str]
    hidden: frozenset[str] = frozenset()


async def score_rows(ctx: Context, rows: Iterable[Grading]) -> dict[uuid.UUID, list[Grading]]:
    ids = sorted({row.id for row in rows})
    found: dict[uuid.UUID, list[Grading]] = {}
    if not ids:
        return found
    for each in await ctx.db.scalars(
        select(Grading).where(
            Grading.pipeline == SCORE,
            Grading.scored_id.in_(ids),
            Grading.scored_check.is_(None),
        )
    ):
        assert each.scored_id is not None
        found.setdefault(each.scored_id, []).append(each)
    return found


async def run_scored(
    ctx: Context,
    current: PublishedTask,
    settings: ContestDefinition,
    extension: Extension,
    row: Grading,
    scored: Sequence[Grading],
    marks: Mapping[str, Fraction] | None = None,
) -> RunScored:
    """The values of a task's submission, worked out on every read, never
    stored. A run the row does not hold waits only when the row's own plan
    holds it and the row failed; any other, such as one a later save added,
    never ran. The programs' numbers are those of the latest of `scored`
    that ended. `marks` is given when the caller read them already.
    """
    scoring = current.definition.scoring
    held = await contestant_view.runs_held(ctx, current)
    failed = row.status != GradingStatus.DONE
    latest = max(scored, key=lambda each: each.attempt, default=None)
    ended = max(
        (each for each in scored if each.status in FINISHED_WITH_RESULT),
        key=lambda each: each.attempt,
        default=None,
    )
    numbers = ended.result if ended is not None else None
    scoring_at = latest.publication_id if latest is not None else row.publication_id
    planned, programs, compiles = await _planned(ctx, current, row, held, scoring_at)
    shown = frozenset(run for run, early in planned.items() if early)
    hidden = frozenset(run for run, early in planned.items() if not early)
    programs_waiting = programs if failed else unreported(numbers, programs)
    entry = settings.entry(current.name)
    due = due_of(entry, extension) if entry is not None else None
    if marks is None:
        marks = await entries.entered_of(ctx, current.id, row.submission_id)

    def work(result: Mapping[str, Any] | None, runs: Collection[str]) -> Worked:
        grading = run_grading(
            held.runs,
            result,
            early=shown,
            waiting=runs if failed else (),
            compiling=held.compiling,
            programs_waiting=programs_waiting,
            compiling_waiting=compiles if failed else (),
        )
        facts = facts_of(due, settings.start, row.submission.submitted_at, grading.compiled)
        outcomes = worked_out(scoring, held.groups, grading, facts, held.columns, marks)
        return Worked(grading, outcomes, facts)

    given = _with_values(row.result, numbers)
    whole = work(given, planned)
    if not hidden:
        # Every run is shown, so the shown runs alone work out the same.
        return RunScored(held, whole, lambda: whole, held.self_reported)
    kept: list[Worked] = []

    def alone() -> Worked:
        if not kept:
            kept.append(work(_only(given, shown), shown))
        return kept[0]

    return RunScored(held, whole, alone, held.self_reported, hidden)


def sample_scored(
    scoring: Scoring, held: RunsHeld, plan: RunPlan, programs: Collection[str]
) -> RunScored:
    """A made-up graded submission's values, worked out as a real one's are,
    for the organisers' preview."""
    result = sample_result(held.runs, plan, programs)
    shown = frozenset(run.id for run in held.runs if run.early)
    marks = sample_marks(scoring.values)

    def work(given: Mapping[str, Any] | None) -> Worked:
        grading = run_grading(held.runs, given, early=shown, waiting=(), compiling=held.compiling)
        assert grading.compiled is not None, "nothing of a sample waits"
        facts = {
            "seconds_late": Fraction(0),
            "seconds": SECONDS,
            "compiled": Fraction(grading.compiled),
        }
        return Worked(
            grading, worked_out(scoring, held.groups, grading, facts, held.columns, marks), facts
        )

    whole, alone = work(result), work(_only(result, shown))
    hidden = frozenset(run.id for run in held.runs if not run.early)
    return RunScored(held, whole, lambda: alone, held.self_reported, hidden)


def _with_values(
    result: Mapping[str, Any] | None, score: Mapping[str, Any] | None
) -> Mapping[str, Any] | None:
    """None while no score row ended."""
    if result is None:
        return None
    return {
        **result,
        "values": (score or {}).get("values") or {},
        "missing": (score or {}).get("missing") or {},
    }


def _only(result: Mapping[str, Any] | None, runs: Collection[str]) -> Mapping[str, Any] | None:
    """What the steps done once gave and the values' programs' numbers are
    kept."""
    if result is None:
        return None
    return {**result, "runs": [run for run in result.get("runs", ()) if run["id"] in runs]}


async def _planned(
    ctx: Context, current: PublishedTask, row: Grading, held: RunsHeld, scoring: str
) -> tuple[dict[str, bool], frozenset[str], frozenset[str]]:
    """The live publication's runs when the graded one is gone, with no
    program or step."""
    found = _publication(current, row.publication_id)
    if found is None:
        log.warning("scores.publication_gone", task=current.id, publication=row.publication_id)
        return {run.id: run.early for run in held.runs}, frozenset(), frozenset()
    plan = (await contestant_view.plan_at(ctx, current.id, found.version)).for_split(
        row.released_split
    )
    scored_at = _publication(current, scoring)
    if scored_at is None:
        programs: frozenset[str] = frozenset()
    elif scored_at.id == found.id:
        programs = _programs(plan)
    else:
        programs = _programs(await contestant_view.plan_at(ctx, current.id, scored_at.version))
    compiles = frozenset(
        each.step for each in plan.pipeline("grading") if each.step in held.compiling
    )
    return {run.id: run.early for run in plan.runs}, programs, compiles


def _programs(plan: RunPlan) -> frozenset[str]:
    return frozenset(
        value.name
        for each in plan.pipeline("score")
        if (value := plan.steps[each.step].value) is not None
    )


def _publication(current: PublishedTask, publication: str) -> Publication | None:
    return next((each for each in current.publications if each.id == publication), None)

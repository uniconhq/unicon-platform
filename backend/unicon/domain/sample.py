"""A made-up graded submission, which the organisers' preview shows as a contestant
would read it.
"""

from collections.abc import Collection, Mapping, Sequence
from fractions import Fraction
from typing import Any

from unicon.domain.blocks.catalogue import ENTERED
from unicon.domain.blocks.evaluate import Column, blocks_in
from unicon.domain.blocks.numbers import decimal_of, exact
from unicon.domain.primitives import shown_outcome
from unicon.domain.run_plan import RunPlan
from unicon.domain.run_task import Run
from unicon.domain.step_artifact import output_type

NUMBER = "number"
OUTCOME = "outcome"
TEXT = "text"
SECONDS = Fraction(600)
"""When the made-up submission came in, in seconds after the contest started."""


def _number(place: int, at: int, column: Column) -> Fraction:
    number = Fraction((place + 1) * (at + 1) * 10)
    if column.at_most is not None:
        number = min(number, column.at_most)
    if column.at_least is not None:
        number = max(number, column.at_least)
    return number


def _kinds(plan: RunPlan) -> dict[str, tuple[str, bool]]:
    kinds: dict[str, tuple[str, bool]] = {}
    for name, report in plan.reports.items():
        step = plan.steps[report.step]
        declared = output_type(step, report.output)
        kind = declared[0] if declared is not None and declared[0] in (NUMBER, OUTCOME) else TEXT
        kinds[name] = (kind, step.gives_once(report.output))
    return kinds


def samples(runs: Sequence[Run], plan: RunPlan) -> list[dict[str, Any]]:
    kinds = _kinds(plan)
    return [
        {
            name: shown_outcome(each, plan.reports[name].outcomes)
            if kinds[name][0] == OUTCOME
            else each
            for name, each in row.items()
        }
        for row in _rows(runs, plan, kinds)
    ]


def _rows(
    runs: Sequence[Run], plan: RunPlan, kinds: Mapping[str, tuple[str, bool]]
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for place, _ in enumerate(runs):
        row: dict[str, Any] = {}
        for at, (name, (kind, once)) in enumerate(kinds.items()):
            if kind == TEXT:
                row[name] = TEXT
                continue
            if kind == OUTCOME:
                row[name] = next(iter(plan.reports[name].outcomes or {}))
                continue
            # An output given once is the same for every run.
            column = plan.reports[name].column()
            row[name] = decimal_of(_number(0 if once else place, at, column))
        found.append(row)
    return found


def sample_result(runs: Sequence[Run], plan: RunPlan, programs: Collection[str]) -> dict[str, Any]:
    kinds = _kinds(plan)
    numbers = {name: once for name, (kind, once) in kinds.items() if kind == NUMBER}
    words = {name: once for name, (kind, once) in kinds.items() if kind == OUTCOME}
    rows = _rows(runs, plan, kinds)
    return {
        "runs": [
            {
                "id": run.id,
                "reports": {name: row[name] for name, once in numbers.items() if not once},
                "outcomes": {name: row[name] for name, once in words.items() if not once},
                "texts": {},
            }
            for run, row in zip(runs, rows, strict=True)
        ],
        "once": {
            "reports": {name: rows[0][name] for name, once in numbers.items() if once}
            if rows
            else {},
            "outcomes": {name: rows[0][name] for name, once in words.items() if once}
            if rows
            else {},
            "texts": {},
            "steps": {},
        },
        "values": {name: decimal_of(Fraction(10 * (at + 1))) for at, name in enumerate(programs)},
    }


def sample_marks(values: Mapping[str, object]) -> dict[str, Fraction]:
    marks: dict[str, Fraction] = {}
    for name, tree in values.items():
        found = blocks_in(tree, ENTERED)
        if found and (most := exact(found[0]["at_most"])) is not None:
            marks[name] = most
    return marks

"""What a pipeline's steps gave, joined: which steps it reads, and result
version 6.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from unicon.domain import exact_json
from unicon.domain.blocks.evaluate import SYSTEM_ERROR
from unicon.domain.run_plan import (
    PipelineKind,
    PipelineStep,
    RunPlan,
    RunStep,
    run_name,
)
from unicon.domain.step_artifact import FINISHED, OUTCOME, VALUES_ERROR, finished, output_type

RESULT_VERSION = 6
SKIPPED = "skipped"
RunState = Literal["skipped", "system_error"]
"""None for a run its steps graded: `skipped` when a part it is made from was
not given, `system_error` when a step faulted or gave nothing for it."""


def results_key(grading: object, step: str, path: str) -> str:
    """Under the step's own prefix, so nothing a primitive or a contestant names
    reaches outside it."""
    return f"results/{grading}/steps/{step}/{path}"


def run_outputs(
    once: Mapping[str, Any], run: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """The number reports and outcome reports of one of a result's runs, with
    what its steps done once gave, which every run has. What the run gave
    itself wins. A formula and a value's program both read these."""
    reports = {**(once.get("reports") or {}), **(run.get("reports") or {})}
    outcomes = {**(once.get("outcomes") or {}), **(run.get("outcomes") or {})}
    return reports, outcomes


def runs_file(result: Mapping[str, Any]) -> bytes:
    """The runs file of a grading's result, which a value's program reads."""
    runs: list[dict[str, Any]] = []
    for run in result["runs"]:
        reports, outcomes = run_outputs(result.get("once") or {}, run)
        kept = {name: run[name] for name in ("id", "key", "state") if name in run}
        runs.append({**kept, "reports": reports, "outcomes": outcomes})
    return exact_json.dumps({"runs": runs}).encode()


def skipped_runs(plan: RunPlan, inputs: Mapping[str, Any]) -> frozenset[str]:
    """Each run made from a part of a contestant input that was not given."""
    return frozenset(
        run.id
        for run in plan.runs
        if any(
            isinstance(value, dict)
            and set(value) == {"part"}
            and str(value["part"]) not in (inputs.get(name) or {}).get("parts", {})
            for name, value in run.key.items()
        )
    )


def step_order(plan: RunPlan, kind: PipelineKind) -> tuple[str, ...]:
    """The steps a `kind` pipeline reads, in order: its own alone. A grading
    reads nothing of the save's, which holds only the planner's builds and
    the checks' copies, nor of the score run's, which holds the values'
    programs."""
    return tuple(dict.fromkeys(held.step for held in plan.pipeline(kind)))


def chain_of(
    plan: RunPlan,
    order: Sequence[str],
    held: Mapping[str, frozenset[str]],
    run: str,
    check: int | None = None,
) -> list[Item]:
    """Never a value's program's. A grading's run goes through no check's
    copy; check `check`'s run through the steps done at the save and that
    check's copies."""
    return [
        (step, None if plan.steps[step].once else run)
        for step in order
        if plan.steps[step].value is None
        and _of_check(plan.steps[step], check)
        and (plan.steps[step].once or run in held.get(step, ()))
    ]


def _of_check(step: RunStep, check: int | None) -> bool:
    return step.check is None or (check is not None and step.check.index == check)


def origin(plan: RunPlan, step: str) -> str:
    found = plan.steps[step].check
    return found.of if found is not None else step


def holds(plan: RunPlan, kind: PipelineKind, step: str, run: str | None) -> bool:
    return any(
        held.step == step and (held.runs is None or run in held.runs)
        for held in plan.pipeline(kind)
    )


def without(steps: Sequence[PipelineStep], left_out: Iterable[str]) -> tuple[PipelineStep, ...]:
    gone = set(left_out)
    return tuple(held for held in steps if held.step not in gone)


@dataclass(frozen=True, slots=True)
class Found:
    id: str
    outputs: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Faulted:
    reason: str


Item = tuple[str, str | None]
"""A workflow step and the run it is done for, none for a step done once."""


def result_of(
    plan: RunPlan,
    kind: PipelineKind,
    skipped: frozenset[str],
    found: Mapping[Item, Found | Faulted],
) -> dict[str, Any]:
    """An item missing from `found` gave nothing. For a save's pipeline,
    each check's `passed` and `failing` are left for its expectations to
    fill."""
    graded = _graded(plan, kind, skipped, found, None)
    result: dict[str, Any] = {
        "schema_version": RESULT_VERSION,
        "runs": graded["runs"],
        "once": graded["once"],
        "error": graded["error"],
        "run_log": None,
    }
    checks = plan.checks() if kind == "save" else ()
    if checks:
        result["checks"] = [
            {
                **{
                    key: value
                    for key, value in _graded(plan, kind, frozenset(), found, index).items()
                    if key in ("runs", "once", "error")
                },
                "passed": False,
                "failing": [],
            }
            for index in checks
        ]
    return result


def _graded(
    plan: RunPlan,
    kind: PipelineKind,
    skipped: frozenset[str],
    found: Mapping[Item, Found | Faulted],
    check: int | None,
) -> dict[str, Any]:
    """The grading a `kind` pipeline did, or check `check`'s within a save's,
    its steps named as the workflow names them."""
    order = step_order(plan, kind)
    runs: list[dict[str, Any]] = []
    error: str | None = None
    held = plan.held_runs()
    shown = {*plan.reports, *(name for run in plan.runs for name in run.key)}
    for place, run in enumerate(plan.runs, start=1):
        chain = chain_of(plan, order, held, run.id, check)
        entry: dict[str, Any] = {"id": run.id, "key": run.key}
        if run.id in skipped:
            runs.append({**entry, "state": SKIPPED, "reports": {}, "outcomes": {}, "texts": {}})
            continue
        reached: list[Item] = []
        for item in chain:
            got = found.get(item)
            if not isinstance(got, Found):
                entry["state"] = SYSTEM_ERROR
                if error is None:
                    error = (
                        got.reason
                        if isinstance(got, Faulted)
                        else _nothing(item[0], run_name(place, run.key))
                    )
                break
            reached.append(item)
            if not finished(got.outputs):
                break
        reports, words, texts = _reports(
            plan, found, [item for item in reached if item[1] is not None]
        )
        for item in reached:
            got = found.get(item)
            if isinstance(got, Found):
                _keep_values_error(texts, got, shown)
        runs.append({**entry, "reports": reports, "outcomes": words, "texts": texts})
    once_items = [
        (step, None)
        for step in order
        if plan.steps[step].once
        and holds(plan, kind, step, None)
        and _counted(plan, (step, None), check)
    ]
    batched = [
        first
        for step in order
        if (plan.steps[step].once_outputs or plan.steps[step].once_outcomes)
        and _counted(plan, (step, None), check)
        and (first := _first(plan, kind, step, found)) is not None
    ]
    once_reached: list[Item] = []
    for item in once_items:
        once_reached.append(item)
        got = found.get(item)
        if not isinstance(got, Found) or not finished(got.outputs):
            break
    once_reports, once_words, once_texts = _reports(
        plan, found, [*once_reached, *batched], once=True
    )
    steps = {
        origin(plan, step): got.outputs[OUTCOME]
        for step, _ in once_items
        if isinstance(got := found.get((step, None)), Found)
    }
    for first in batched:
        got = found[first]
        assert isinstance(got, Found)
        given = got.outputs[OUTCOME]
        once_outcomes = plan.steps[first[0]].once_outcomes or ()
        steps[origin(plan, first[0])] = given if given in once_outcomes else FINISHED
    values: dict[str, Any] = {}
    missing: dict[str, str] = {}
    for step, _ in once_items:
        value = plan.steps[step].value
        if value is None or value.report is None:
            continue
        got = found.get((step, None))
        if isinstance(got, Found) and finished(got.outputs) and value.report in got.outputs:
            values[value.name] = got.outputs[value.report]
        elif isinstance(got, Found):
            missing[value.name] = _no_number(value.name, value.report, got.outputs)
        elif error is None:
            error = got.reason if isinstance(got, Faulted) else _nothing(step)
    return {
        "runs": runs,
        "once": {
            "reports": once_reports,
            "outcomes": once_words,
            "texts": once_texts,
            "steps": steps,
        },
        "values": values,
        "missing": missing,
        "error": error,
    }


def _first(
    plan: RunPlan, kind: PipelineKind, step: str, found: Mapping[Item, Found | Faulted]
) -> Item | None:
    """In the order its batch holds them."""
    for held in plan.pipeline(kind):
        if held.step != step:
            continue
        for run in held.runs or ():
            if isinstance(found.get((step, run)), Found):
                return step, run
    return None


def _counted(plan: RunPlan, item: Item, check: int | None) -> bool:
    found = plan.steps[item[0]].check
    return found is None if check is None else found is not None and found.index == check


def score_of(plan: RunPlan, found: Mapping[Item, Found | Faulted]) -> dict[str, Any]:
    """Only a program's step that faulted or gave nothing is a fault of the
    score run, never a run's."""
    graded = _graded(plan, "score", frozenset(), found, None)
    return {key: graded[key] for key in ("values", "missing", "error")}


def with_score(
    entry: Mapping[str, Any], score: Mapping[str, Any], error: str | None
) -> dict[str, Any]:
    """`missing` is read by the check's sentences, and the save's result
    then drops it."""
    return {
        **entry,
        "values": dict(score["values"]),
        "missing": dict(score["missing"]),
        "error": error,
    }


def unreported(result: Mapping[str, Any] | None, values: Iterable[str]) -> frozenset[str]:
    """Those of `values` that neither have a number nor say why they have
    none: still to come, or failed and waiting for a manager."""
    given = {**((result or {}).get("values") or {}), **((result or {}).get("missing") or {})}
    return frozenset(name for name in values if name not in given)


def all_passed(result: Mapping[str, Any] | None) -> bool:
    """What a save's checking needs for its publication to take over."""
    if result is None:
        return False
    steps = (result.get("once") or {}).get("steps") or {}
    return (
        all(run.get("state") != SYSTEM_ERROR for run in result.get("runs", ()))
        and all(outcome == FINISHED for outcome in steps.values())
        and all(check.get("passed") is True for check in result.get("checks", ()))
    )


def _no_number(name: str, report: str, outputs: Mapping[str, Any]) -> str:
    if VALUES_ERROR in outputs:
        return f"The program of {name} gave no values: {outputs[VALUES_ERROR]}"
    if outputs[OUTCOME] != FINISHED:
        return f"The program of {name} ended {outputs.get('ended', outputs[OUTCOME])}."
    return f"The program of {name} wrote no {report}."


def _nothing(step: str, run: str | None = None) -> str:
    return f"The step {step} gave nothing" + (f" for {run}." if run else ".")


def _text(found: Found, name: str) -> dict[str, str]:
    return {"output": found.id, "name": name}


def _keep_values_error(texts: dict[str, Any], found: Found, shown: Collection[str]) -> None:
    """A program's `values_error` stays on the run even when the workflow
    does not name it, so organisers can read why it gave no value. It is never
    kept under a name a run entry may show a contestant (`shown`), so they do
    not reach it. One the workflow already names is left as that name."""
    named = {ref["name"] for ref in texts.values()}
    for name in found.outputs:
        if name.split(".")[-1] != VALUES_ERROR:
            continue
        # A text's name in the result is one word. A program output's dot
        # becomes an underscore, and the ref still names the output.
        key = name.replace(".", "_")
        if name in named or key in shown:
            continue
        texts[key] = _text(found, name)


def _reports(
    plan: RunPlan,
    found: Mapping[Item, Found | Faulted],
    items: Sequence[Item],
    *,
    once: bool = False,
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    """Texts are named, not copied, so a 64 KB text on each of a thousand
    runs leaves the result small. An output a step done per run gives the
    same for every item is read only for the reports given `once`."""
    reports: dict[str, Any] = {}
    words: dict[str, str] = {}
    texts: dict[str, Any] = {}
    for name, entry in sorted(plan.reports.items()):
        for step, run in items:
            got = found.get((step, run))
            if (
                origin(plan, step) != entry.step
                or not isinstance(got, Found)
                or entry.output not in got.outputs
                or (run is not None and plan.steps[step].gives_once(entry.output) != once)
            ):
                continue
            declared = output_type(plan.steps[step], entry.output)
            if declared is not None and declared[0] == "number":
                reports[name] = got.outputs[entry.output]
            elif declared is not None and declared[0] == OUTCOME:
                words[name] = got.outputs[entry.output]
            elif declared is not None and declared[0] == "text":
                texts[name] = _text(got, entry.output)
    return reports, words, texts

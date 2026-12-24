import math
from collections.abc import Mapping, Sequence

from unicon.domain.checks import CHECKS_ROOM, RUNS_KEPT, TaskCheck, check_room, copy_of
from unicon.domain.content import named_by
from unicon.domain.definitions import DEFAULT_MAX_SIZE, TaskDefinition
from unicon.domain.grading import WALL_CEILING, wall_of
from unicon.domain.primitives import exec_declaration
from unicon.domain.run_plan.models import (
    CheckStep,
    FileFact,
    PinnedWorkflow,
    PipelineStep,
    ReleasedSplit,
    RunEntry,
    RunPlan,
    RunPlanCheck,
    RunStep,
    most_boxes,
)
from unicon.domain.run_plan.planner import _Planner
from unicon.domain.run_plan.records import PipelineKind
from unicon.domain.run_plan.values import (
    FromContestant,
    FromStep,
    Inputs,
    Plain,
    TaskFile,
    Written,
    replaced,
)
from unicon.domain.run_task import RunTask, key_json
from unicon.domain.run_workflow import RunWorkflowCheck
from unicon.domain.types import FILES
from unicon.domain.workflow_definition import RunWorkflow
from unicon.domain.workflow_warnings import workflow_warnings
from unicon.domain.yaml_models import Problem

LITTLE_OUTPUT_MB = 8
"""Few programs print or leave as much in one run, so the save speaks of a
limit only below it."""
NO_VALUES = (
    "This task has no values, so a submission gets no score. If it should get one, add a value."
)


def plan_runs(
    definition: TaskDefinition,
    workflow: RunWorkflow,
    checked: RunWorkflowCheck,
    task: RunTask,
    *,
    ref: str,
    workflow_id: str,
    commit: str,
    task_files: Mapping[str, FileFact],
    workflow_files: Mapping[str, FileFact],
    inner_workflows: tuple[PinnedWorkflow, ...] = (),
) -> RunPlanCheck:
    """The plan of the task `definition`. A value's `exec` program is
    compiled at the save and run once per grading, after the grading's runs.
    The plan holds both splits of a grading: the one made before any
    release, and when a release moves anything, the one made while the
    task's results are released (`RunPlan.released`).
    """
    planner = _Planner(
        definition,
        definition.scoring,
        workflow,
        checked,
        task,
        task_files,
    )
    for step in workflow.steps:
        planner.bind(step.id, step.with_)
    problems = [*planner.shown_outputs(), *planner.once_problems()]
    problems += planner.builds(exec_declaration())
    if task.programs:
        problems += planner.programs(exec_declaration())
    if problems:
        return RunPlanCheck(problems, None)
    pipelines = planner.pipelines()
    early_released = task.early(released=True)
    released = (
        ReleasedSplit(early=tuple(run.id for run in task.runs if run.id in early_released))
        if early_released != task.early()
        else None
    )
    whole = planner.whole()
    copied, save, problems = _check_copies(
        task, planner.run_steps(), pipelines.get("save", ()), whole
    )
    if problems:
        return RunPlanCheck(problems, None)
    refused = [*planner.fit(pipelines), *planner.refusals()] or _copies_refused(
        task, save, whole, task_files, len(planner.reports())
    )
    if save:
        pipelines = {"save": save, **{k: v for k, v in pipelines.items() if k != "save"}}
    steps = {**planner.run_steps(), **copied}
    plan = RunPlan(
        workflow=PinnedWorkflow(
            ref=ref,
            id=workflow_id,
            commit=commit,
            files=dict(sorted(workflow_files.items())),
            environment=workflow.environment,
        ),
        inner_workflows=inner_workflows,
        task_files=dict(sorted(task_files.items())),
        contestant=planner.contestant_entries(),
        runs=tuple(
            RunEntry(id=run.id, key=key_json(run.key), early=run.early) for run in task.runs
        ),
        steps=steps,
        pipelines=pipelines,
        reports=planner.reports(),
        notes=(
            *([] if definition.scoring.values else [NO_VALUES]),
            *(f"In {ref}: {each['message']}" for each in workflow_warnings(workflow, checked)),
            *planner.notes(),
            *task.release_notes(),
            *_cores_notes(definition, pipelines, steps),
            *_output_notes(checked, steps, len(task.runs)),
        ),
        released=released,
        cores=definition.cores,
        disk=definition.disk,
    )
    return RunPlanCheck([], plan, refused)


def _cores_notes(
    definition: TaskDefinition,
    pipelines: Mapping[PipelineKind, Sequence[PipelineStep]],
    steps: Mapping[str, RunStep],
) -> list[str]:
    """That programs may wait for a core, when the task's `cores` is fewer
    than the boxes one item of a step uses at once."""
    if definition.cores is None:
        return []
    most = most_boxes(steps, (held for each in pipelines.values() for held in each))
    if definition.cores >= most:
        return []
    return [
        f"The task's cores are {definition.cores}, fewer than the {most} programs a step runs "
        "at once, so they may wait for a core and run past their wall time limit."
    ]


def _output_notes(checked: RunWorkflowCheck, steps: Mapping[str, RunStep], runs: int) -> list[str]:
    """What each program of a step may print and leave, when the step's runs
    are so many that it is under `LITTLE_OUTPUT_MB`."""
    found: list[str] = []
    for name, resolved in checked.steps.items():
        limits, step = resolved.declaration.limits, steps[name]
        if step.once or limits is None or limits.program_output_mb is None:
            continue
        share = math.floor(100 * limits.output_mb / (runs * step.boxes)) / 100
        if share < min(LITTLE_OUTPUT_MB, limits.program_output_mb):
            found.append(
                f"Each program of the step {name} may print and leave at most {share:g} MB "
                f"in a run, as the step's {runs} runs share {limits.output_mb} MB."
            )
    return found


def _check_copies(
    task: RunTask,
    steps: Mapping[str, RunStep],
    own: Sequence[PipelineStep],
    whole: Sequence[PipelineStep],
) -> tuple[dict[str, RunStep], tuple[PipelineStep, ...], list[Problem]]:
    """Each check's copies of the steps graded per submission, and the
    save's pipeline with them after its `own` steps; or what refuses them.
    None when the task has no checks.
    """
    if not task.checks:
        return {}, (), []
    order = list(dict.fromkeys(held.step for held in whole))
    problems: list[Problem] = []
    copied: dict[str, RunStep] = {}
    save = list(own)
    for check in task.checks:
        rename = {step: copy_of(check.index, step) for step in order}
        taken = next((name for name in rename.values() if name in steps), None)
        if taken is not None:
            problems.append(
                Problem(
                    path=("checks", check.index - 1),
                    message=f"Unicon names this check's copy of a step {taken}, which the "
                    "workflow's step of that name already takes. Remove the check, or rename "
                    "that step.",
                )
            )
            continue
        for step in order:
            copied[rename[step]] = _copied(steps[step], step, check, rename, task)
        for each in whole:
            save.append(each.model_copy(update={"step": rename[each.step]}))
    return copied, tuple(save), problems


def _copies_refused(
    task: RunTask,
    save: Sequence[PipelineStep],
    whole: Sequence[PipelineStep],
    task_files: Mapping[str, FileFact],
    reports: int,
) -> list[Problem]:
    """The first limit the checks' copies in the `save` pipeline pass."""
    if not task.checks:
        return []
    large = [problem for check in task.checks for problem in _too_large(task, check, task_files)]
    if large:
        return large
    total = wall_of([held.limits.time_ms for held in save])
    ceiling = WALL_CEILING.total_seconds()
    if total > ceiling:
        return [
            Problem(
                path=("checks",),
                message=f"The save's steps and its checks take {math.ceil(total / 60)} "
                f"minutes, but a pipeline may take at most {int(ceiling // 60)}. Give fewer "
                "checks.",
            )
        ]
    room = len(task.checks) * check_room(
        [key_json(run.key) for run in task.runs], reports, len({held.step for held in whole})
    )
    if room > CHECKS_ROOM:
        return [
            Problem(
                path=("checks",),
                message=f"A failed check keeps up to {RUNS_KEPT} of its runs in the save's "
                f"result, so these {len(task.checks)} checks could keep {room} bytes, more than "
                f"the {CHECKS_ROOM} they may. Give fewer checks.",
            )
        ]
    return []


def _too_large(
    task: RunTask, check: TaskCheck, task_files: Mapping[str, FileFact]
) -> list[Problem]:
    """A file or folder a check gives that holds more than the contestant may
    give that input, or that part of it."""
    found: list[Problem] = []
    for name, given in check.given.items():
        contestant = task.contestant[name]
        for number, path in enumerate(given.paths, start=1):
            most = contestant.form.max_size or DEFAULT_MAX_SIZE
            if contestant.part_details:
                _, most = contestant.part_details[number - 1]
            size = sum(task_files[each].size for each in named_by(task_files, path))
            if size > most:
                found.append(
                    Problem(
                        path=("checks", check.index - 1, "submit", name),
                        message=f"{path} holds {size} bytes, more than the {most} the contestant "
                        f"may give as {f'part {number} of {name}' if given.parts else name}.",
                    )
                )
    return found


def _copied(
    step: RunStep, of: str, check: TaskCheck, rename: Mapping[str, str], task: RunTask
) -> RunStep:
    """Check `check`'s copy of `step`: done at the save, for every run,
    given what the check gives where the contestant's inputs were."""

    return step.model_copy(
        update={
            "class_": "save_once" if step.once else "save_per_run",
            "check": CheckStep(index=check.index, of=of),
            "inputs": (
                _for_check(step.inputs, check, rename, task) if step.inputs is not None else None
            ),
            "items": (
                {
                    run: item.model_copy(
                        update={"inputs": _for_check(item.inputs, check, rename, task)}
                    )
                    for run, item in step.items.items()
                }
                if step.items is not None
                else None
            ),
        }
    )


def _for_check(
    inputs: Inputs, check: TaskCheck, rename: Mapping[str, str], task: RunTask
) -> Inputs:
    """`inputs` as a check's copy is given them: a contestant's file or folder
    by the check's task path, any other contestant value by the check's value,
    and a step graded per submission by the check's copy of it."""

    def one(value: Written) -> Written:
        match value:
            case FromContestant(name, part):
                given = check.part(name, part)
                return TaskFile(str(given)) if task.contestant[name].type in FILES else Plain(given)
            case FromStep(step, output):
                return FromStep(rename.get(step, step), output)
            case _:
                return value

    return {port: replaced(value, one) for port, value in inputs.items()}

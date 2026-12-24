"""The facts of a task's files, worked out from its plan with the
planner's rules: the value of each workflow input in each call, the
task's own jobs and the locked environment. No plan is
stored: Unicon plans a publication again from its files when it reads it."""

import math
from collections.abc import Mapping
from typing import Any

from unicon.domain.checks import TaskCheck
from unicon.domain.ci_files.jobs import FILES_TOO_LARGE, VALUE_MAX, VALUE_TOO_LARGE
from unicon.domain.ci_files.main_file import PrimitiveUse, WorkflowUse
from unicon.domain.ci_files.task_file import Call, OwnJob, TaskFacts
from unicon.domain.definitions import Part, TaskDefinition
from unicon.domain.environment import EnvironmentLock
from unicon.domain.grading import CHECKOUT_ALLOWANCE, wall_of
from unicon.domain.run_plan.models import PipelineStep, RunPlan
from unicon.domain.run_plan.records import PIPELINES, RUN_ENTRY_KB
from unicon.domain.run_plan.values import (
    FromContestant,
    Inputs,
    Links,
    NamedFiles,
    PerRun,
    Plain,
    Programs,
    Several,
    TaskFile,
    Written,
    write,
)
from unicon.domain.run_task.models import RunTask
from unicon.domain.types import FILES, declared
from unicon.domain.yaml_models import Problem


def step_path(step: str) -> str:
    """A plan step's path in the files: its ids joined by `.`, since an
    artifact's name may not hold `/`."""
    return step.replace("/", ".")


def minutes_of(held: list[PipelineStep]) -> int:
    """A step job's `timeout-minutes`: its wall time and the checkout
    allowance, up to whole minutes, which is all Forgejo takes."""
    seconds = wall_of([each.limits.time_ms for each in held])
    return math.ceil((seconds + CHECKOUT_ALLOWANCE.total_seconds()) / 60)


def memory_of(held: list[PipelineStep]) -> int:
    """A step's memory in MB: the most any of its containers is given."""
    return max(each.limits.memory_mb for each in held)


def held_steps(plan: RunPlan, kind: str) -> dict[str, list[PipelineStep]]:
    """Each step of a pipeline by its id, with the pipeline steps it holds."""
    found: dict[str, list[PipelineStep]] = {}
    for each in plan.pipeline(kind):  # type: ignore[arg-type]
        found.setdefault(each.step, []).append(each)
    return found


def _given(given: object, files: bool) -> TaskFile | Plain:
    return TaskFile(str(given)) if files else Plain(given)


def call_values(
    task: RunTask, declarations: Mapping[str, Any], check: TaskCheck | None = None
) -> dict[str, Written | PerRun]:
    """Each workflow input's value in one call. An input the task leaves out
    is not passed."""
    found: dict[str, Written | PerRun] = {}
    for name, declaration in declarations.items():
        kind = declared(declaration)
        files = isinstance(kind, dict) and kind.get("type") in FILES
        if name in task.contestant:
            keys = [run.key.get(name) for run in task.runs]
            parts: list[int | None] = [key.number for key in keys if isinstance(key, Part)]
            each = [
                FromContestant(name, part)
                if check is None
                else _given(check.part(name, part), files)
                for part in (parts or [None])
            ]
            found[name] = PerRun(tuple(each)) if parts else each[0]
        elif task.runs and name in task.runs[0].key:
            found[name] = PerRun(tuple(_given(run.key[name], files) for run in task.runs))
        elif name in task.settings:
            found[name] = _given(task.settings[name], files)
    return found


def _own_ports(inputs: Inputs) -> dict[str, Written]:
    """A job's port of several values is one port for each, by its name or
    its place."""
    found: dict[str, Written] = {}
    for port, value in inputs.items():
        match value:
            case NamedFiles(files):
                found |= {f"{port}/{name}": each for name, each in files.items()}
            case Several(values):
                found |= {f"{port}/{index}": each for index, each in enumerate(values)}
            case Programs() | Links():
                raise AssertionError("a job of the task's own runs one program")
            case _:
                found[port] = value
    return found


def task_facts(
    plan: RunPlan,
    task: RunTask,
    *,
    workflow: WorkflowUse,
    declarations: Mapping[str, Any],
    pins: tuple[WorkflowUse, ...],
    exec_use: PrimitiveUse,
    lock: EnvironmentLock | None,
    results_origin: str,
) -> TaskFacts:
    """The facts of a planned task's files. `pins` holds the workflows a
    build step may read, the task's own first."""
    builds: list[OwnJob] = []
    scores: list[OwnJob] = []
    for kind in PIPELINES:
        for name in held_steps(plan, kind):
            step = plan.steps[name]
            if kind == "score" or (kind == "save" and step.check is None):
                own = OwnJob(step_path(name), exec_use, _own_ports(step.inputs or {}))
                (builds if kind == "save" else scores).append(own)
    return TaskFacts(
        workflow=workflow,
        grade=Call(call_values(task, declarations)),
        checks=[Call(call_values(task, declarations, check)) for check in task.checks],
        lock=lock,
        pins=pins,
        builds=builds,
        scores=scores,
        results_max=len(plan.runs) * RUN_ENTRY_KB * 1024,
        results_origin=results_origin,
    )


def size_problems(facts: TaskFacts, task: TaskDefinition) -> list[Problem]:
    """Each value the task's calls pass over `VALUE_MAX`, such as a column
    of too many runs."""
    columns = set(task.columns)
    graded = facts.grade.values
    problems = [
        Problem(path=("runs",) if name in columns else ("inputs", name), message=VALUE_TOO_LARGE)
        for name, value in graded.items()
        if _too_large(value)
    ]
    if _task_lines(graded) > VALUE_MAX:
        problems.append(Problem(path=("inputs",), message=FILES_TOO_LARGE))
    for index, call in enumerate(facts.checks):
        problems += [
            Problem(path=("checks", index, "submit", name), message=VALUE_TOO_LARGE)
            for name, value in call.values.items()
            if _too_large(value) and graded.get(name) != value
        ]
        if _task_lines(call.values) > VALUE_MAX >= _task_lines(graded):
            problems.append(Problem(path=("checks", index, "submit"), message=FILES_TOO_LARGE))
    return problems


def _too_large(value: Written | PerRun) -> bool:
    return len(write(value).encode()) > VALUE_MAX


def _task_lines(values: Mapping[str, Written | PerRun]) -> int:
    """The bytes of every task path the values name, a line each: what one
    step's checkout is given at most, in one variable."""
    each = [
        one
        for value in values.values()
        for one in (value.values if isinstance(value, PerRun) else (value,))
    ]
    return sum(len(f"/{file.path}\n".encode()) for file in each if isinstance(file, TaskFile))

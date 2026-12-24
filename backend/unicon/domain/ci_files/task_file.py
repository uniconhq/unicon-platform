"""A task's files: `task.yaml`, the settings no CI file holds, `lock.json`,
and the Forgejo files `grade.yml`, `save.yml` and `score.yml`, which say what
runs. A draft whose workflow is not pinned keeps its whole request in `task.yaml`.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from unicon.domain import exact_json
from unicon.domain.ci_files.jobs import (
    CONTAINER,
    RUNS_ON,
    UPLOAD,
    Repo,
    StepJob,
    job_keys,
    step_job,
)
from unicon.domain.ci_files.main_file import (
    MAIN_FILE,
    PrimitiveUse,
    WorkflowUse,
    typed_value,
)
from unicon.domain.content import in_ci_folder
from unicon.domain.definitions.basics import TASK_FILE
from unicon.domain.environment import LOCK_FILE, LOCK_VERSION, EnvironmentLock
from unicon.domain.run_plan.values import (
    FromContestant,
    PerRun,
    Plain,
    TaskFile,
    Written,
    read,
    write,
)
from unicon.domain.types import declared
from unicon.domain.uploads import ATTRIBUTES_FILE
from unicon.domain.workflow_definition import EXEC
from unicon.domain.yaml_models import dump_yaml, load_yaml

GRADE_PATH = ".forgejo/workflows/grade.yml"
SAVE_PATH = ".forgejo/workflows/save.yml"
SCORE_PATH = ".forgejo/workflows/score.yml"
UNICON_PATHS = (TASK_FILE, LOCK_FILE, GRADE_PATH, SAVE_PATH, SCORE_PATH)


def unicon_writes(path: str) -> bool:
    """Whether Unicon writes the task's file or folder at `path`. No person
    changes one."""
    return path == ATTRIBUTES_FILE or path in UNICON_PATHS or in_ci_folder(path)


FETCH = "fetch"
FETCH_MINUTES = 5
"""`fetch`'s `timeout-minutes`: one download of at most a few MB."""
FETCH_SCRIPT = (
    'case "$RESULTS" in "$ORIGIN"/*) ;; '
    '*) echo "fetch: the results link is not the store\'s" >&2; exit 1 ;; esac\n'
    "mkdir -p step/out\n"
    'curl --fail --silent --show-error --max-redirs 0 --proto "=${{ORIGIN%%:*}}" '
    '--max-filesize {most} --output step/out/runs.json "$RESULTS"'
)
"""Only from the store's own origin and scheme, with no redirect."""


@dataclass(frozen=True, slots=True)
class Call:
    values: Mapping[str, Written | PerRun] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OwnJob:
    """A job of the task's own, not the workflow's: a `build-*` step at the
    save or an `exec-*` value program. Both run exec."""

    path: str
    primitive: PrimitiveUse
    ports: Mapping[str, Written]


@dataclass(frozen=True, slots=True)
class TaskFacts:
    """What building a task's files needs beside the request, worked out at
    the save; a draft leaves what it could not work out empty. `pins` are
    the workflows a build reads, the task's own first."""

    workflow: WorkflowUse | None = None
    grade: Call = Call()
    checks: Sequence[Call] = ()
    lock: EnvironmentLock | None = None
    pins: Sequence[WorkflowUse] = ()
    builds: Sequence[OwnJob] = ()
    scores: Sequence[OwnJob] = ()
    results_max: int = 0
    results_origin: str = ""


def _task_yaml(request: Mapping[str, Any], facts: TaskFacts) -> bytes:
    if facts.workflow is None:
        return dump_yaml(dict(request))
    settings = {
        name for name, value in facts.grade.values.items() if isinstance(value, TaskFile | Plain)
    }
    form = {
        name: each for name, each in (request.get("inputs") or {}).items() if name not in settings
    }
    apart = ("name", "inputs", "workflow", "runs")
    kept = {key: value for key, value in request.items() if key not in apart}
    # In the order `read_task` gives them back, so saving it again changes nothing.
    return dump_yaml({"name": request["name"], "inputs": form, **kept})


def _call(facts: TaskFacts, call: Call, prefix: str, needs: Sequence[str] = ()) -> dict[str, Any]:
    job: dict[str, Any] = {"needs": list(needs)} if needs else {}
    sha = ""
    if facts.workflow is not None:
        job["uses"] = f"{facts.workflow.repo}/{MAIN_FILE}@{facts.workflow.sha}"
        sha = facts.workflow.sha
    given = {
        "workflow_sha": sha,
        "prefix": prefix,
        "run": "${{ inputs.run }}",
        **{name: write(value) for name, value in call.values.items()},
    }
    return job | {"with": given}


def _dispatch(*names: str) -> dict[str, Any]:
    return {"workflow_dispatch": {"inputs": {name: {"required": True} for name in names}}}


CONCURRENCY = {"group": "${{ fromJSON(inputs.run).line }}", "cancel-in-progress": True}
"""A second start of a grading cancels the pipeline of its first, queued or
running. Forgejo ignores a called workflow's, so it sits in each file Unicon
dispatches."""


def _dispatched(names: tuple[str, ...], jobs: dict[str, Any]) -> bytes:
    return dump_yaml({"on": _dispatch(*names), "concurrency": CONCURRENCY, "jobs": jobs})


def _own(facts: TaskFacts, job: OwnJob, needs: str) -> dict[str, Any]:
    return step_job(
        StepJob(
            step=job.path,
            use=str(EXEC),
            needs=(needs,) if needs else (),
            cache=job.primitive.cache,
            command=job.primitive.command,
            types=job.primitive.ports,
            ports={name: write(value) for name, value in job.ports.items()},
            repos={
                index: Repo(f"pins/{index}", pin.repo, pin.sha)
                for index, pin in enumerate(facts.pins)
            },
            own=True,
        )
    )


def _grade(facts: TaskFacts) -> bytes:
    return _dispatched(("run",), {"grade": _call(facts, facts.grade, "")})


def _save(facts: TaskFacts) -> bytes | None:
    if not facts.builds and not facts.checks:
        return None
    keys = job_keys([job.path for job in facts.builds])
    jobs: dict[str, Any] = {}
    for index, (key, job) in enumerate(zip(keys, facts.builds, strict=True)):
        jobs[key] = _own(facts, job, keys[index - 1] if index else "")
    for number, call in enumerate(facts.checks, start=1):
        jobs[f"c{number}"] = _call(facts, call, f"c{number}-", keys[-1:])
    return _dispatched(("run",), jobs)


def _score(facts: TaskFacts) -> bytes | None:
    if not facts.scores:
        return None
    jobs: dict[str, Any] = {
        FETCH: {
            "runs-on": RUNS_ON,
            "timeout-minutes": FETCH_MINUTES,
            "container": CONTAINER,
            "steps": [
                {
                    "run": FETCH_SCRIPT.format(most=facts.results_max),
                    "env": {"RESULTS": "${{ inputs.results }}", "ORIGIN": facts.results_origin},
                },
                {"uses": UPLOAD, "with": {"name": f"out-{FETCH}", "path": "step/out"}},
            ],
        }
    }
    keys = job_keys([job.path for job in facts.scores])
    for index, (key, job) in enumerate(zip(keys, facts.scores, strict=True)):
        jobs[key] = _own(facts, job, keys[index - 1] if index else FETCH)
    return _dispatched(("run", "results"), jobs)


def build_task(request: Mapping[str, Any], facts: TaskFacts) -> dict[str, bytes | None]:
    """Every file of the task Unicon writes, none for one the task has not,
    so a save removes it. A half-done request builds too.
    """
    return {
        TASK_FILE: _task_yaml(request, facts),
        LOCK_FILE: exact_json.dumps(facts.lock.model_dump(mode="json")).encode()
        if facts.lock is not None
        else None,
        GRADE_PATH: _grade(facts),
        SAVE_PATH: _save(facts),
        SCORE_PATH: _score(facts),
    }


@dataclass(frozen=True, slots=True)
class Pinned:
    """The workflow `grade.yml` calls: its reference, `owner/name@version`,
    and its inputs as declared."""

    ref: str
    inputs: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ReadTask:
    request: dict[str, Any]
    lock: EnvironmentLock | None = None


def _grade_call(grade: bytes) -> dict[str, Any]:
    document = load_yaml(grade)
    call = document.get("jobs", {}).get("grade") if isinstance(document, dict) else None
    if not isinstance(call, dict):
        raise ValueError("grade.yml is not of Unicon's shape")
    return call


def pinned_use(grade: bytes | None) -> WorkflowUse | None:
    if grade is None:
        return None
    repo, found, sha = str(_grade_call(grade).get("uses", "")).rpartition(f"/{MAIN_FILE}@")
    return WorkflowUse(repo, sha) if found and not repo.startswith("./") else None


def _as_requested(value: Written, kind: Any) -> Any:
    match value:
        case FromContestant(_, part):
            return part
        case TaskFile(path):
            return path
        case Plain(given):
            return typed_value(given, kind)
        case _:
            raise ValueError("grade.yml is not of Unicon's shape")


def _joined(task: Mapping[str, Any], grade: bytes, pinned: Pinned) -> dict[str, Any]:
    """The request `task.yaml` and `grade.yml` were split from, each value
    typed back as the workflow declares it."""
    given = _grade_call(grade).get("with", {})
    form = task.get("inputs") or {}
    inputs: dict[str, Any] = {}
    columns: dict[str, list[Any]] = {}
    for name, declaration in pinned.inputs.items():
        kind = declared(declaration)
        kind = kind.get("type") if isinstance(kind, dict) else None
        if name in form:
            inputs[name] = form[name]
        if name not in given:
            continue
        value = read(given[name])
        if isinstance(value, PerRun):
            columns[name] = [_as_requested(each, kind) for each in value.values]
        elif not isinstance(value, FromContestant):
            inputs[name] = _as_requested(value, kind)
    request: dict[str, Any] = {"name": task["name"]} if "name" in task else {}
    request["workflow"] = pinned.ref
    if inputs:
        request["inputs"] = inputs
    if columns:
        count = len(next(iter(columns.values())))
        request["runs"] = [
            {name: column[index] for name, column in columns.items()} for index in range(count)
        ]
    return request | {key: value for key, value in task.items() if key not in request}


def read_task(
    task: bytes | None,
    lock: bytes | None = None,
    grade: bytes | None = None,
    pinned: Pinned | None = None,
) -> ReadTask:
    """An empty request for no `task.yaml`. `ValueError` for files not of
    Unicon's shape."""
    if task is None:
        return ReadTask({})
    document = load_yaml(task)
    if not isinstance(document, dict):
        raise ValueError("task.yaml is not of Unicon's shape")
    request = _joined(document, grade, pinned) if grade is not None and pinned else document
    return ReadTask(request, _lock_of(lock) if lock is not None else None)


def _lock_of(content: bytes) -> EnvironmentLock | None:
    """None for one written in another version, so the next save prepares its
    packages again."""
    written = json.loads(content)
    if not isinstance(written, dict) or written.get("version") != LOCK_VERSION:
        return None
    return EnvironmentLock.model_validate(written)

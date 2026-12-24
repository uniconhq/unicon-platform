"""A task planned from its request over its files. `read_sources` reads what a
plan needs, once, and `plan` works the plan out of it, reading nothing. A
publication is planned the same way when it is read, and kept for this process.

How a saved workflow becomes a run plan, in order:

1. The workflow and those inside it are read: `WorkflowReader.open`, in `workflow_boxes`.
2. Their steps become one flat list: `flatten`, in `domain/workflow_boxes.py`.
3. Each step's inputs and outputs are checked: `domain/run_workflow.py`.
4. The task is checked against it, its runs, groups and values:
   `domain/run_task/task_check.py` and `binder.py`.
5. The plan is made: `domain/run_plan/plan.py` and `planner.py`.
6. A save writes the plan's facts into the files Forgejo runs:
   `domain/ci_files/facts.py` and `task_file.py`.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from unicon.domain.ci_files.facts import size_problems, task_facts
from unicon.domain.ci_files.main_file import WorkflowUse, workflow_repo
from unicon.domain.ci_files.task_file import TaskFacts
from unicon.domain.content import ConflictToken, FileSet, WrittenEdit, blob_id, named_by
from unicon.domain.definitions import TaskDefinition, task_of
from unicon.domain.environment import PLATFORMS, Asked, EnvironmentLock
from unicon.domain.errors import Forbidden, NotFound
from unicon.domain.identity import PLATFORM, Identity
from unicon.domain.ids import TaskId, VersionId, WorkflowId
from unicon.domain.primitives import exec_declaration
from unicon.domain.run_plan import FileFact, RunPlan, files_named, plan_runs
from unicon.domain.run_plan.environment_plan import asked_of, cuda_of, with_environment
from unicon.domain.run_plan.models import PinnedWorkflow
from unicon.domain.run_task import RunTask, check_run_task, manifest_files
from unicon.domain.run_workflow import WorkflowFiles
from unicon.domain.uploads import may_be_pointer, upload_info
from unicon.domain.workflow_definition import RunWorkflow, WorkflowRef
from unicon.domain.yaml_models import InvalidDefinition, Path, Problem, path_text
from unicon.runtime.context import Context
from unicon.services.publications import task_files
from unicon.services.publications.workflow_boxes import (
    Expanded,
    OpenedWorkflow,
    WorkflowReader,
    primitive_use,
)


@dataclass(frozen=True, slots=True)
class TaskFiles:
    """The files at a task's head with what a save writes over them. `read`
    holds the head's files that were read, by token: each upload's pointer and
    each `program.yaml` a plan needs.
    """

    head: FileSet
    written: Mapping[str, WrittenEdit] = field(default_factory=dict)
    read: Mapping[ConflictToken, bytes] = field(default_factory=dict)

    def tokens(self) -> dict[str, ConflictToken]:
        """Every file there is after the save, by path."""
        return {
            **{path: each for path, each in self.head.tokens.items() if path not in self.written},
            **{
                path: blob_id(edit.content)
                for path, edit in self.written.items()
                if edit.content is not None
            },
        }

    def content(self, path: str) -> bytes | None:
        """None for a file that is not there, or was not read."""
        if path in self.written:
            return self.written[path].content
        token = self.head.tokens.get(path)
        return self.read.get(token) if token is not None else None

    def size(self, path: str) -> int:
        """An upload's own, not its pointer's."""
        content = self.content(path)
        if content is None:
            return self.head.sizes[path]
        info = upload_info(content)
        return info.size if info is not None else len(content)


@dataclass(frozen=True, slots=True)
class Sources:
    """What a task's plan is worked out of. `lock` is the one its packages are
    taken from, when it is prepared for what they ask; `problems` say why
    there is no definition or no workflow."""

    request: Mapping[str, Any]
    files: TaskFiles
    lock: EnvironmentLock | None
    results_origin: str
    definition: TaskDefinition | None = None
    workflow: OpenedWorkflow | None = None
    problems: tuple[Problem, ...] = ()

    def uses(self) -> dict[str, str]:
        """Forgejo's own key for each workflow version the task uses."""
        if self.workflow is None:
            return {}
        return {
            str(self.workflow.ref): self.workflow.key,
            **{pin.use: pin.key for pin in self.workflow.expanded.pins},
        }


@dataclass(frozen=True, slots=True)
class SaveRules:
    """What only a save is held to, beside the limits and policy the plan's own
    checks give apart (`RunPlanCheck.refused`): a task already live is planned
    and graded past a rule made since. `previous` is the live publication's
    task, and `problems` what the contest finds wrong with this one."""

    previous: RunTask | None
    submitted: bool
    problems: tuple[Problem, ...]


@dataclass(frozen=True, slots=True)
class PlannedTask:
    """A task planned over its files, `tokens` being every file it has.
    `keys` is Forgejo's own key for each workflow it uses, by name, and
    `asked` what each set of packages asks for, held by `facts.lock` once they
    are prepared."""

    definition: TaskDefinition
    task: RunTask
    plan: RunPlan
    facts: TaskFacts
    asked: Asked
    keys: Mapping[str, str]
    tokens: Mapping[str, ConflictToken]

    @property
    def unprepared(self) -> bool:
        return self.facts.lock is None and any(each.requirements() for each in self.asked.values())

    @property
    def checked_first(self) -> bool:
        """Whether a save row checks it before it goes live, and submissions
        are graded again only then."""
        return bool(self.plan.pipeline("save"))


async def read_sources(
    ctx: Context,
    as_: Identity,
    task: TaskId,
    head: FileSet,
    written: Mapping[str, WrittenEdit],
    request: Mapping[str, Any],
    lock: EnvironmentLock | None,
) -> Sources:
    origin = ctx.adapters.objects.link_origin()
    definition: TaskDefinition | None = None
    workflow: OpenedWorkflow | None = None
    problems: tuple[Problem, ...] = ()
    manifests: set[str] = set()
    try:
        definition = task_of(request)
        workflow = await WorkflowReader(ctx, as_).open(definition.workflow)
        if workflow.checked is not None:
            manifests = manifest_files(definition, workflow.checked)
    except InvalidDefinition as invalid:
        problems = tuple(invalid.errors)
    except NotFound, Forbidden:
        assert definition is not None
        problems = (unopened(definition.workflow),)
    tokens = {
        token
        for path, token in head.tokens.items()
        if path not in written
        and (path in manifests or path not in head.sizes or may_be_pointer(head.sizes[path]))
    }
    read = await ctx.adapters.content.read_blobs(as_, task, tokens) if tokens else {}
    files = TaskFiles(head, written, read)
    return Sources(request, files, lock, origin, definition, workflow, problems)


def plan(sources: Sources, rules: SaveRules | None = None) -> PlannedTask | list[Problem]:
    """The plan, or every problem that leaves none, each with its path in the
    request, or the folder or file it is about. With `rules`, what only a save
    refuses is a problem too.
    """
    definition, opened = sources.definition, sources.workflow
    if definition is None or opened is None:
        return [*sources.problems]
    flat, checked = opened.expanded.flat, opened.checked
    if flat is None or checked is None:
        return [_workflow_problem(opened.ref, each) for each in opened.expanded.problems]
    if unrun := _cannot_run(opened.ref, opened.definition, opened.expanded):
        return unrun
    limits = checked.refused if rules is not None else []
    if problems := [*checked.problems, *limits]:
        return [_workflow_problem(opened.ref, each) for each in problems]
    present = sources.files.tokens()
    found = check_run_task(
        definition,
        flat.workflow,
        checked,
        present.keys(),
        {
            path: content
            for path in manifest_files(definition, checked)
            if (content := sources.files.content(path)) is not None
        },
        previous=rules.previous if rules is not None else None,
        submitted=rules is not None and rules.submitted,
    )
    refused = [*found.refused, *rules.problems] if rules is not None else []
    if found.task is None or refused:
        return [*found.problems, *refused]
    named = files_named(flat.workflow, found.task)
    planned = plan_runs(
        definition,
        flat.workflow,
        checked,
        found.task,
        ref=str(opened.ref),
        workflow_id=str(opened.id),
        commit=str(opened.at),
        task_files={
            path: FileFact(size=sources.files.size(path), blob=present[path])
            for path in _named(present, named.task)
        },
        workflow_files=_workflow_facts(opened.files, named.workflow),
        inner_workflows=tuple(
            PinnedWorkflow(
                ref=pin.use,
                id=str(pin.workflow),
                commit=str(pin.at),
                files=_workflow_facts(
                    opened.expanded.inner_files[index], named.inner.get(index, ())
                ),
                environment=pin.environment,
            )
            for index, pin in enumerate(opened.expanded.pins, start=1)
        ),
    )
    refused = planned.refused if rules is not None else []
    if planned.plan is None or refused:
        return [*planned.problems, *refused]
    return _with_packages(sources, definition, opened, found.task, planned.plan, rules)


def _with_packages(
    sources: Sources,
    definition: TaskDefinition,
    opened: OpenedWorkflow,
    task: RunTask,
    run_plan: RunPlan,
    rules: SaveRules | None,
) -> PlannedTask | list[Problem]:
    """The plan with the packages `sources.lock` holds for it, if it does."""
    asked = asked_of(run_plan, definition.environment, task.contestant)
    locked = matching(sources.lock, asked, cuda_of(run_plan))
    if locked:
        run_plan = with_environment(run_plan, locked, task.contestant)
    own = _repo(opened.id, opened.at)
    facts = task_facts(
        run_plan,
        task,
        workflow=own,
        declarations=opened.request.get("inputs") or {},
        pins=(own, *(_repo(pin.workflow, pin.at) for pin in opened.expanded.pins)),
        exec_use=primitive_use(exec_declaration()),
        lock=locked,
        results_origin=sources.results_origin,
    )
    if rules is not None and (oversized := size_problems(facts, definition)):
        return oversized
    keys = {use.rsplit("@", 1)[0]: key for use, key in sources.uses().items()}
    return PlannedTask(definition, task, run_plan, facts, asked, keys, sources.files.tokens())


def unopened(ref: WorkflowRef) -> Problem:
    return Problem(
        path=("workflow",),
        message=f"Unicon cannot open the workflow {ref}: there is no such version. Check its "
        "name and version.",
    )


def _repo(workflow: WorkflowId, at: VersionId) -> WorkflowUse:
    return WorkflowUse(workflow_repo(workflow), str(at))


def _named(present: Iterable[str], entries: Iterable[str]) -> list[str]:
    return sorted({path for entry in entries for path in named_by(present, entry)})


def _workflow_facts(files: WorkflowFiles, entries: Iterable[str]) -> dict[str, FileFact]:
    return {
        path: FileFact(size=files.sizes[path], blob=files.tokens[path])
        for path in _named(files.paths, entries)
    }


def _workflow_problem(ref: WorkflowRef, problem: Problem) -> Problem:
    where = f" ({path_text(problem['path'])})" if problem["path"] else ""
    return Problem(
        path=("workflow",),
        message=f"The workflow {ref} has a problem{where}: {problem['message']} "
        "Choose another version of it, or ask its owner to fix it.",
    )


_INNER_BAD = re.compile(r"^`([^`]+)`: (.*)$", re.DOTALL)


def _cannot_run(ref: WorkflowRef, workflow: RunWorkflow, expanded: Expanded) -> list[Problem]:
    """A `use:` expand could not read, in the words a task's check has
    always given. The same `use:` is named once, on the first step that
    writes it.
    """
    opened = {pin.use for pin in expanded.pins}
    tried: set[str] = set()
    problems: list[Problem] = []
    for index, step in enumerate(workflow.steps):
        use = str(step.use)
        if use in tried:
            continue
        tried.add(use)
        if use in expanded.primitives or use in opened:
            continue
        at: Path = ("steps", index, "use")
        said = next((problem for problem in expanded.problems if problem["path"] == at), None)
        if said is None:
            continue
        problems.append(
            Problem(
                path=("workflow",),
                message=(
                    f"In the workflow {ref}, the step {step.id} cannot run: {said['message']}"
                ),
            )
        )
    # A primitive inside a box is named on the flat path, which is how expand
    # writes that problem. The outer step itself did open.
    said_inner: set[str] = set()
    for problem in expanded.problems:
        match = _INNER_BAD.match(problem["message"])
        if match is None or match.group(1) in said_inner:
            continue
        said_inner.add(match.group(1))
        problems.append(
            Problem(
                path=("workflow",),
                message=(
                    f"In the workflow {ref}, the step {match.group(1)} cannot run: {match.group(2)}"
                ),
            )
        )
    return problems


async def published_at(ctx: Context, task: TaskId, at: VersionId) -> PlannedTask:
    """Kept for this process. `ValueError` for one that no longer plans."""

    async def work() -> PlannedTask:
        files = await ctx.adapters.content.list_files(PLATFORM, task, at=at)
        found = await task_files.read_listed(ctx, task, files)
        planned = plan(
            await read_sources(ctx, PLATFORM, task, files, {}, found.request, found.lock)
        )
        if not isinstance(planned, PlannedTask):
            raise ValueError(f"the publication at {at} does not plan: {planned}")
        return planned

    return await ctx.memo.remembered(f"published.{task}.{at}", task_files.KEPT, work)


def matching(
    lock: EnvironmentLock | None, asked: Asked, cuda: int | None
) -> EnvironmentLock | None:
    """`lock` when it is prepared for exactly what each set `asked` asks,
    solved for a CUDA when `cuda` is one."""
    if lock is None or set(lock.sets) != set(asked):
        return None
    for key, environment in asked.items():
        expected = environment.requirements()
        if set(lock.sets[key]) != set(PLATFORMS):
            return None
        for languages in lock.sets[key].values():
            if set(languages) != set(expected):
                return None
            if any(
                not entry.conda
                or entry.asked != expected[language]
                or (entry.cuda is None) != (cuda is None)
                for language, entry in languages.items()
            ):
                return None
    return lock

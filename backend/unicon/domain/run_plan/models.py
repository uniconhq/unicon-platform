from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field

from unicon.domain.content import named_by
from unicon.domain.definitions import VALUE_NAME
from unicon.domain.environment import Environment
from unicon.domain.machines import Ask
from unicon.domain.plan_basics import ReportEntry, StepLimits
from unicon.domain.run_plan.records import (
    BLOB_ID,
    COMMIT,
    ONCE,
    PIPELINES,
    PipelineKind,
    RunId,
    StepClass,
    StepId,
)
from unicon.domain.run_plan.values import (
    FromContestant,
    FromStep,
    Inputs,
    TaskFile,
    WorkflowFile,
    each_written,
)
from unicon.domain.types import Type
from unicon.domain.yaml_models import Model, Problem


class FileFact(Model):
    """A file a step is given: its size in bytes, an upload's own from its
    pointer.
    """

    size: Annotated[int, Field(ge=0)]
    blob: Annotated[str, Field(pattern=BLOB_ID)]


class PinnedWorkflow(Model):
    """The run workflow the task names, at the commit its version stood at
    when the task was saved.
    """

    ref: str
    id: Annotated[str, Field(min_length=1)]
    commit: Annotated[str, Field(pattern=COMMIT)]
    files: dict[str, FileFact] = Field(default_factory=dict)
    environment: Environment | None = None


class PartDetails(Model):
    title: str | None = None
    max_size: Annotated[int, Field(ge=1)]


class ContestantEntry(Model):
    """An input the contestant gives. `max_size` is the largest part's when the
    input is given in parts. `part_details` is one per part, in order, when
    a part has a title or its own size.
    """

    type: Type
    options: tuple[str, ...] | None = None
    parts: Annotated[int, Field(ge=1)] | None = None
    max_size: Annotated[int, Field(ge=1)] | None = None
    part_details: tuple[PartDetails, ...] | None = None


class RunEntry(Model):
    """A run: its key with a part as `{part: <n>}`, and whether it is early,
    its results shown during the contest.
    """

    id: RunId
    key: dict[str, Any]
    early: bool


@dataclass(frozen=True, slots=True)
class Beside:
    """The step runs the contestant's code beside a file contestants are not
    shown."""

    file: TaskFile | WorkflowFile


@dataclass(frozen=True, slots=True)
class Reads:
    """The step reads one that is tainted itself."""

    step: str


type Tainted = Beside | Reads


class Item(Model):
    inputs: Inputs
    tainted: Tainted | None = None


class ValueStep(Model):
    """The value a step serves the `exec` program of, never a workflow
    step's."""

    name: Annotated[str, Field(pattern=VALUE_NAME.pattern)]
    report: str | None = None


class CheckStep(Model):
    index: Annotated[int, Field(ge=1)]
    of: StepId


class RunStep(Model):
    """One workflow step bound to the task's values: its inputs once or an
    item per run, by run id. A value's program is two steps of its own
    (`value`): compiled once at the save, and run once per grading after the
    runs it reads.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    class_: StepClass = Field(alias="class")
    cache: bool
    boxes: Annotated[int, Field(ge=1)]
    outputs: dict[str, str]
    words: dict[str, tuple[str, ...]] | None = None
    once_outputs: tuple[str, ...] | None = None
    once_outcomes: tuple[str, ...] | None = None
    compiled: Literal[True] | None = None
    tainted: Tainted | None = None
    value: ValueStep | None = None
    check: CheckStep | None = None
    inputs: Inputs | None = None
    items: dict[RunId, Item] | None = None

    @property
    def once(self) -> bool:
        return self.class_ in ONCE

    def gives_once(self, output: str) -> bool:
        """Whether the step gives its output `output` once: it is done once,
        or gives the output the same for every item."""
        return self.once or output in (self.once_outputs or ())


class PipelineStep(Model):
    """One step of a pipeline: its memory the most any option the contestant
    may choose needs. `memory_by` gives, for each contestant enum input a limit
    follows, such as the language, the memory each of its options needs,
    which a grading reserves for the submission's own (`RunPlan.chosen`).
    """

    step: StepId
    runs: tuple[RunId, ...] | None = Field(default=None, min_length=1)
    limits: StepLimits
    memory_by: dict[str, dict[str, int]] = Field(default_factory=dict)

    def chosen(self, inputs: Mapping[str, Any]) -> PipelineStep:
        """The step as a submission's `inputs` runs it. When any input it
        follows is not given, or is an option the plan no longer offers, as
        on a regrade, it keeps the plan's most."""
        allowed: list[int] = []
        for name, by in self.memory_by.items():
            value = inputs.get(name, {}).get("value")
            if value not in by:
                return self
            allowed.append(by[value])
        if not allowed:
            return self
        limits = self.limits.model_copy(update={"memory_mb": min(allowed)})
        return self.model_copy(update={"limits": limits})


def most_boxes(steps: Mapping[str, RunStep], held: Iterable[PipelineStep]) -> int:
    return max((steps[each.step].boxes for each in held), default=1)


class ReleasedSplit(Model):
    """The split a grading takes when it is made while the task's results
    are released: the ids of the runs shown then.
    """

    early: tuple[RunId, ...]


@dataclass(frozen=True, slots=True)
class FilesRead:
    """What one pipeline step reads, a folder's files each by itself."""

    task: frozenset[str] = frozenset()
    workflow: frozenset[str] = frozenset()
    contestant: frozenset[tuple[str, int | None]] = frozenset()
    outputs: frozenset[tuple[str, str]] = frozenset()


class RunPlan(Model):
    """A task's plan, worked out at its save and again from a publication's
    files whenever one is read, with the task's `cores` and `disk`, what its
    machines need at least when it sets them."""

    workflow: PinnedWorkflow
    inner_workflows: tuple[PinnedWorkflow, ...] = ()
    task_files: dict[str, FileFact]
    contestant: dict[str, ContestantEntry]
    runs: tuple[RunEntry, ...]
    steps: dict[StepId, RunStep]
    pipelines: dict[PipelineKind, tuple[PipelineStep, ...]]
    reports: dict[str, ReportEntry]
    notes: tuple[str, ...] = ()
    released: ReleasedSplit | None = None
    cores: int | None = None
    disk: int | None = None
    cuda: int | None = None
    """The most CUDA major its packages were solved for, when it uses a GPU."""

    def uses_gpu(self) -> bool:
        """Whether a step of any pipeline asks for a GPU."""
        return any(step.limits.gpus for steps in self.pipelines.values() for step in steps)

    def pinned(self, pin: int) -> PinnedWorkflow:
        if pin == 0:
            return self.workflow
        return self.inner_workflows[pin - 1]

    def ask(self, steps: Sequence[PipelineStep]) -> Ask:
        """What a pipeline made of `steps` asks of a machine: the most memory
        of a step, since they run one after another, and, when a step uses a
        GPU, the most GPUs and GPU memory of a step and the CUDA its packages
        were solved for."""
        gpus = max((step.limits.gpus for step in steps), default=0)
        return Ask(
            memory_mb=max((step.limits.memory_mb for step in steps), default=0),
            cores=self.cores or most_boxes(self.steps, steps),
            disk_gb=self.disk,
            gpus=gpus or None,
            gpu_memory_mb=max(step.limits.gpu_memory_mb for step in steps) or None,
            cuda=self.cuda if gpus else None,
        )

    def pipeline(self, kind: PipelineKind) -> tuple[PipelineStep, ...]:
        return self.pipelines.get(kind, ())

    def for_split(self, released: bool) -> RunPlan:
        """The plan as a grading made `released` or not reads it."""
        split = self.released
        if not released or split is None:
            return self
        early = set(split.early)
        return self.model_copy(
            update={
                "runs": tuple(
                    run.model_copy(update={"early": run.id in early}) for run in self.runs
                ),
                "released": None,
            }
        )

    def chosen(self, inputs: Mapping[str, Any]) -> RunPlan:
        return self.model_copy(
            update={
                "pipelines": {
                    kind: tuple(step.chosen(inputs) for step in steps)
                    for kind, steps in self.pipelines.items()
                }
            }
        )

    def items_of(self, held: PipelineStep) -> list[tuple[str | None, Inputs]]:
        step = self.steps[held.step]
        if held.runs is None:
            return [(None, step.inputs or {})]
        items = step.items or {}
        return [(run, items[run].inputs) for run in held.runs]

    def held_runs(self) -> dict[StepId, frozenset[RunId]]:
        found: dict[StepId, set[RunId]] = {}
        for kind in PIPELINES:
            for held in self.pipeline(kind):
                found.setdefault(held.step, set()).update(held.runs or ())
        return {step: frozenset(runs) for step, runs in found.items()}

    def files_read(self, held: PipelineStep) -> FilesRead:
        task: set[str] = set()
        workflow: set[str] = set()
        contestant: set[tuple[str, int | None]] = set()
        outputs: set[tuple[str, str]] = set()
        for _, inputs in self.items_of(held):
            for value in each_written(inputs.values()):
                match value:
                    case TaskFile(path):
                        task |= named_by(self.task_files, path)
                    case WorkflowFile(path, pin):
                        workflow |= named_by(self.pinned(pin or 0).files, path)
                    case FromContestant(name, part):
                        contestant.add((name, part))
                    case FromStep(step, output):
                        outputs.add((step, output))
                    case _:
                        pass
        return FilesRead(
            frozenset(task), frozenset(workflow), frozenset(contestant), frozenset(outputs)
        )

    def task_paths(self) -> tuple[str, ...]:
        """Every file of the publication a step is given, but one only a
        check's copies are given, on which no grading depends."""
        copies: set[str] = set()
        graded: set[str] = set()
        for kind in PIPELINES:
            for held in self.pipeline(kind):
                read = self.files_read(held).task
                (copies if self.steps[held.step].check is not None else graded).update(read)
        return tuple(
            sorted(path for path in self.task_files if path in graded or path not in copies)
        )

    def checks(self) -> tuple[int, ...]:
        return tuple(
            sorted({step.check.index for step in self.steps.values() if step.check is not None})
        )


@dataclass(frozen=True, slots=True)
class RunPlanCheck:
    """`problems` leave no plan. `refused` is the limits and policy a save
    refuses the plan for; a publication already made is graded all the same.
    """

    problems: list[Problem]
    plan: RunPlan | None
    refused: list[Problem] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class FilesNamed:
    """The task's files and folders, and the workflow's, that a step is
    given in some run. `inner` is the same for each pin from 1.
    """

    task: frozenset[str]
    workflow: frozenset[str]
    inner: dict[int, frozenset[str]] = field(default_factory=dict)

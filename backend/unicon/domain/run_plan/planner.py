import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from unicon.domain.definitions import (
    DEFAULT_MAX_SIZE,
    PUBLIC_FOLDER,
    Part,
    Scoring,
    TaskDefinition,
)
from unicon.domain.grading import WALL_CEILING, wall_of
from unicon.domain.plan_basics import ReportEntry, StepLimits
from unicon.domain.port_values import scalar_to_text
from unicon.domain.primitives import (
    BATCH_SCALED,
    LIMIT_NAMES,
    PROGRAM,
    PROGRAMS,
    SOURCE,
    FromInput,
    Given,
    Port,
    PrimitiveDeclaration,
    code_of,
    exec_room_mb,
)
from unicon.domain.run_plan.environment_plan import save_build
from unicon.domain.run_plan.models import (
    Beside,
    ContestantEntry,
    FileFact,
    Item,
    PartDetails,
    PipelineStep,
    Reads,
    RunStep,
    Tainted,
)
from unicon.domain.run_plan.plan_helpers import (
    _declared,
    _number,
    _outcome_words,
    _pages,
    _references_in,
    _words,
    run_name,
    step_class,
)
from unicon.domain.run_plan.records import (
    _READS,
    _UNSHOWN,
    BOX_MEMORY,
    BUILT,
    ONCE,
    PIPELINE_WORDS,
    PROGRAM_MB,
    RUNS_FILE,
    SHOWN_DURING,
    PipelineKind,
    StepClass,
)
from unicon.domain.run_plan.values import (
    FromContestant,
    FromStep,
    Inputs,
    Links,
    NamedFiles,
    Plain,
    Programs,
    RunsFile,
    Several,
    TaskFile,
    Value,
    WorkflowFile,
    Written,
)
from unicon.domain.run_task import (
    SHOWN_WORDS,
    RunTask,
    key_json,
    listed,
    once_problems,
    picks,
    results,
)
from unicon.domain.run_workflow import COLUMN_TYPES, ResolvedStep, RunWorkflowCheck
from unicon.domain.types import FILES, Type
from unicon.domain.workflow_definition import RunWorkflow, whole_reference
from unicon.domain.yaml_models import Path, Problem, is_number


@dataclass
class _Bound:
    """One run of a step, or its one run when done once."""

    inputs: Inputs
    hidden: list[Hidden]
    tainted: Tainted | None
    limits: dict[str, int] = field(default_factory=dict)
    memory_by: dict[str, dict[str, int]] = field(default_factory=dict)


type Hidden = TaskFile | WorkflowFile
"""A file contestants are not shown."""
_GRADED: dict[StepClass, StepClass] = {
    "save_once": "grading_once",
    "save_per_run": "grading_per_run",
}
"""A workflow step that reads nothing of the contestant's still runs in each
grading. Only the planner's own steps run at the save: its builds and each
check's copies."""


def _plain(value: object, port: Port) -> Plain:
    return Plain(scalar_to_text(value) if port.type is Type.TEXT else value)


def _programs(inputs: Inputs) -> Mapping[str, Inputs]:
    linked = inputs.get(PROGRAMS)
    return linked.programs if isinstance(linked, Programs) else {}


class _Planner:
    def __init__(
        self,
        definition: TaskDefinition,
        scoring: Scoring,
        workflow: RunWorkflow,
        checked: RunWorkflowCheck,
        task: RunTask,
        task_files: Mapping[str, FileFact],
    ) -> None:
        self.definition = definition
        self.scoring = scoring
        self.workflow = workflow
        self.checked = checked
        self.task = task
        self.task_files = task_files
        self.contestant = frozenset(task.contestant)
        self.repeated = frozenset(task.runs[0].key) if task.runs else frozenset()
        """The inputs whose value differs per run, the contestant's given in
        parts among them."""
        self.classes: dict[str, StepClass] = {}
        self.reading: dict[str, StepClass] = {}
        """What each workflow step reads, as `step_class` classes it. A step
        reading nothing of the contestant's is classed as if done at the save,
        though it runs in each grading (`_GRADED`)."""
        self.reads: dict[str, list[str]] = {}
        self.raising: dict[str, list[str]] = {}
        self.bound: dict[tuple[str, str | None], _Bound] = {}
        self.once_ms: dict[str, int] = {}
        self.compiling: set[str] = set()
        """The steps that compile the contestant's code, whose compile error
        `compiled` reads."""
        self.program_steps: dict[str, RunStep] = {}

    # Binding

    def bind(self, step_id: str, given: Mapping[str, Any]) -> None:
        resolved = self.checked.steps[step_id]
        reading, read = step_class(given, self.contestant, self.repeated, self.reading)
        self.reading[step_id] = reading
        kind = _GRADED.get(reading, reading)
        self.classes[step_id] = kind
        self.reads[step_id] = read
        self.raising[step_id] = self._raising(resolved, given)
        runs_contestant = any(
            program.controlled_by & self.contestant
            for program in (resolved.program, *resolved.programs.values())
        )
        declaration = resolved.declaration
        assert declaration.limits is not None
        self.once_ms[step_id] = declaration.limits.once_time_ms or 0
        for run in self.task.runs if kind not in ONCE else [None]:
            values, carried = self._bind_all(given, declaration.inputs, run)
            hidden = list(dict.fromkeys(carried))
            tainted: Tainted | None = (
                Beside(hidden[0])
                if runs_contestant and hidden
                else next((Reads(each) for each in read if self._of(each, run).tainted), None)
            )
            bound = _Bound(values, hidden, tainted)
            bound.limits = self._item_limits(resolved, values, {})
            bound.memory_by = {
                name: {
                    option: self._item_limits(resolved, values, {name: option})["memory_mb"]
                    for option in self.task.contestant[name].offered
                }
                for name in self._choosing(resolved, values)
            }
            self.bound[(step_id, run.id if run is not None else None)] = bound
        if self._contestant_source(given):
            self.compiling.add(step_id)

    def _of(self, step_id: str, run: Any) -> _Bound:
        if self.classes[step_id] in ONCE or run is None:
            return self.bound[(step_id, None)]
        return self.bound[(step_id, run.id)]

    def _bind_all(
        self, given: Mapping[str, Any], ports: Mapping[str, Port], run: Any
    ) -> tuple[dict[str, Value], list[Hidden]]:
        """Each port's value in `run`, but an optional input's the task leaves
        out, and the hidden files they carry."""
        values: dict[str, Value] = {}
        hidden: list[Hidden] = []
        for name, raw in given.items():
            value, carried = self._bind(raw, ports[name], run)
            if value is not None:
                values[name] = value
            hidden += carried
        return values, hidden

    def _bind(self, raw: Any, port: Port, run: Any) -> tuple[Value | None, list[Hidden]]:
        """None for an optional input the task leaves out."""
        if port.type is Type.PROGRAMS:
            programs: dict[str, Inputs] = {}
            hidden: list[Hidden] = []
            for name, given in raw.items():
                programs[name], carried = self._bind_all(given, port.inputs or {}, run)
                hidden += carried
            return Programs(programs), hidden
        if port.type is Type.LINKS:
            return Links(tuple(raw)), []
        if port.type is Type.NAMED_FILES:
            files, hidden = self._bind_each(raw.values(), port, run)
            named = zip(raw, files, strict=True)
            return NamedFiles({name: file for name, file in named if file is not None}), hidden
        if isinstance(raw, list):
            items, hidden = self._bind_each(raw, port, run)
            held = tuple(each for each in items if each is not None)
            return Several(held) if held else None, hidden
        return self._bind_one(raw, port, run)

    def _bind_each(
        self, raws: Iterable[object], port: Port, run: Any
    ) -> tuple[list[Written | None], list[Hidden]]:
        found = [self._bind_one(raw, port, run) for raw in raws]
        return [value for value, _ in found], [each for _, carried in found for each in carried]

    def _bind_one(self, raw: object, port: Port, run: Any) -> tuple[Written | None, list[Hidden]]:
        found = whole_reference(raw, flat=True) if isinstance(raw, str) else None
        if found is None:
            return _plain(raw, port), []
        if found.kind == "workflow":
            file = WorkflowFile(found.name, found.pin)
            return file, [file]
        if found.kind == "steps":
            assert found.port is not None
            return FromStep(found.name, found.port), self._of(found.name, run).hidden
        name = found.name
        if name in self.contestant:
            part = run.key.get(name) if run is not None else None
            return FromContestant(name, part.number if isinstance(part, Part) else None), []
        given = self._given(name, run)
        if given is None:
            return None, []
        if self.workflow.inputs[name].type in FILES:
            assert isinstance(given, str)
            task_file = TaskFile(given)
            return task_file, [task_file] if self._hidden(given, name, run) else []
        return _plain(given, port), []

    def _given(self, name: str, run: Any) -> Any:
        if run is not None and name in run.key:
            return run.key[name]
        if name in self.task.settings:
            given = self.task.settings[name]
            assert isinstance(given, str | bool) or is_number(given), (
                "the save refuses a setting that is not text, a number or true/false"
            )
            return given
        return None

    def _hidden(self, path: str, name: str, run: Any) -> bool:
        """Whether contestants are not shown a task file during the contest: one
        under `public/` is served with the statement, and one the input
        `name` gives in `run` is shown when `show` shows that input then, as
        a setting or as a field of a run entry holding `run`.
        """
        if path.startswith(PUBLIC_FOLDER):
            return False
        if name in listed(self.scoring.show, "inputs", SHOWN_DURING):
            return False
        if run is None:
            return True
        for of, fields in picks(self.scoring.show, SHOWN_DURING).items():
            if name in fields and run.id in self.task.groups.get(of, ()):
                return False
        return True

    def _raising(self, resolved: ResolvedStep, given: Mapping[str, Any]) -> list[str]:
        found: list[str] = []
        programs = given.get(PROGRAMS)
        for name, sources in resolved.declaration.limits_from.items():
            if name not in BATCH_SCALED:
                continue
            for source in sources:
                if isinstance(source, FromInput):
                    raws = [given.get(source.input)]
                elif isinstance(programs, dict):
                    key = source.program_input
                    raws = [each.get(key) for each in programs.values() if isinstance(each, dict)]
                else:
                    raws = []
                for each in _references_in(raws):
                    if each.kind == "inputs" and each.name not in self.contestant:
                        found.append(each.name)
        return list(dict.fromkeys(found))

    # Limits

    def _words_of(self, step: str) -> dict[str, tuple[str, ...]] | None:
        outputs = {**self.checked.steps[step].outputs, **self.task.manifest_outputs.get(step, {})}
        return _outcome_words(outputs)

    def _choosing(self, resolved: ResolvedStep, inputs: Inputs) -> list[str]:
        """The contestant's enum inputs a limit of this run follows, through a
        source's `values`, such as the language its compile needs memory
        for."""
        programs = _programs(inputs).values()
        found: list[str] = []
        for sources in resolved.declaration.limits_from.values():
            for source in sources:
                if source.values is None:
                    continue
                if isinstance(source, FromInput):
                    raws = [inputs.get(source.input)]
                else:
                    raws = [each.get(source.program_input) for each in programs]
                found += [raw.name for raw in raws if isinstance(raw, FromContestant)]
        return list(dict.fromkeys(found))

    def _limit_value(self, port: Port, value: Value, chosen: Mapping[str, str]) -> Given | None:
        """What a limit source reads of a port's bound value: its number, or
        for an enum the words it may be."""
        enum = port.type is Type.ENUM
        match value:
            case Plain(given) if enum:
                return frozenset({given})
            case FromStep(step, output) if enum:
                return frozenset((self._words_of(step) or {})[output])
            case FromContestant(name) if enum:
                offered = self.task.contestant[name].offered
                return frozenset({chosen[name]} if name in chosen else offered)
            case Plain(given) if _number(given):
                number: Given = given
                return number
        return None

    def _limit_values(
        self,
        declaration: PrimitiveDeclaration,
        inputs: Inputs,
        chosen: Mapping[str, str],
    ) -> tuple[dict[str, Given], dict[str, dict[str, Given]]]:
        def numbers(ports: Mapping[str, Port], given: Inputs) -> dict[str, Given]:
            defaults = {
                name: Plain(port.default)
                for name, port in ports.items()
                if port.default is not None
            }
            return {
                name: found
                for name, value in {**defaults, **given}.items()
                if name in ports
                and (found := self._limit_value(ports[name], value, chosen)) is not None
            }

        given = _programs(inputs)
        inner = declaration.inputs[PROGRAMS].inputs or {} if given else {}
        return numbers(declaration.inputs, inputs), {
            name: numbers(inner, values) for name, values in given.items()
        }

    def _item_limits(
        self, resolved: ResolvedStep, inputs: Inputs, chosen: Mapping[str, str]
    ) -> dict[str, int]:
        """One run's limits. Its memory adds the files exec copies into its
        boxes' tmpfs, which are charged to the container and not the box,
        and is at least its boxes' memory limits, those files and exec's
        room. The primitive caps its step at this figure, handed to it in
        the step's job, and does not work it out again.
        """
        declaration = resolved.declaration
        numbers, programs = self._limit_values(declaration, inputs, chosen)
        limits = declaration.item_limits(numbers, programs)
        programs_given = _programs(inputs).values()
        kb = sum(PROGRAM_MB * 1024 for values in (inputs, *programs_given) if PROGRAM in values)
        boxes_mb = sum(
            box
            for each in (numbers, *programs.values())
            if not isinstance(box := each.get(BOX_MEMORY, 0), frozenset)
        )
        least = math.ceil(boxes_mb + Decimal(kb) / 1024) + exec_room_mb()
        limits["memory_mb"] = max(limits["memory_mb"] + math.ceil(kb / 1024), least)
        return limits

    def _largest(self, name: str) -> int:
        """The most any part of the input may hold, which is what an old
        reader of `max_size` still sees.
        """
        contestant = self.task.contestant[name]
        if contestant.type not in FILES:
            return 0
        if contestant.part_details:
            return max(size for _, size in contestant.part_details)
        return contestant.form.max_size or DEFAULT_MAX_SIZE

    def _part_details(self, name: str) -> tuple[PartDetails, ...] | None:
        contestant = self.task.contestant[name]
        if not contestant.part_details:
            return None
        return tuple(
            PartDetails(title=title, max_size=size) for title, size in contestant.part_details
        )

    # The steps the planner adds

    def builds(self, exec_: PrimitiveDeclaration) -> list[Problem]:
        """A `build-<step>` step at the save for each step whose source is
        the task's own, so the same for every grading. It compiles and runs
        nothing, so a source that does not compile refuses the publication
        before it takes over.
        """
        problems: list[Problem] = []
        for step in self.workflow.steps:
            given = step.with_.get(PROGRAMS)
            sources = (
                {f"build-{step.id}-{name}": values for name, values in given.items()}
                if isinstance(given, dict)
                else {f"build-{step.id}": step.with_}
            )
            for build, values in sources.items():
                if not self._own_source(values):
                    continue
                if build in self.classes or build in self.program_steps:
                    taken = (
                        f"The workflow has a step called {build}"
                        if build in self.classes
                        else f"Another source of the workflow's is checked as {build}"
                    )
                    problems.append(
                        Problem(
                            path=("workflow",),
                            message=f"{taken}, the name the check that {step.id}'s source "
                            "compiles takes. Rename that step.",
                        )
                    )
                    continue
                ports = self.checked.steps[step.id].declaration.inputs
                if isinstance(given, dict):
                    ports = ports[PROGRAMS].inputs or {}
                source = {key: values[key] for key in BUILT if key in values}
                inputs, _ = self._bind_all(source, ports, None)
                if PROGRAM in inputs:
                    self._build(build, exec_, inputs, None)
        return problems

    def _contestant_source(self, given: Mapping[str, Any]) -> bool:
        """Whether a program the step gives reads a contestant input,
        directly or through an earlier step.
        """
        programs = given.get(PROGRAMS)
        held = programs.values() if isinstance(programs, dict) else ()
        sources = [
            code_of(given),
            *(code_of(each) for each in held if isinstance(each, dict)),
        ]
        return any(
            (each.kind == "inputs" and each.name in self.contestant)
            or (each.kind == "steps" and _READS[self.reading[each.name]][0])
            for each in _references_in(sources)
        )

    def once_problems(self) -> list[Problem]:
        """A step given a `program`, `language` or `entry`, its own or a
        program's, that differs by run: it compiles once for every item of a
        batch, so its batch would build programs that differ, and tell the
        first one's for all of them.
        """
        problems: list[Problem] = []
        for step in self.workflow.steps:
            programs = step.with_.get(PROGRAMS)
            held = (
                [each for each in programs.values() if isinstance(each, dict)]
                if isinstance(programs, dict)
                else []
            )
            built = [given.get(key) for given in (step.with_, *held) for key in BUILT]
            if any(
                (each.kind == "inputs" and each.name in self.repeated)
                or (each.kind == "steps" and _READS[self.classes[each.name]][1])
                for each in _references_in(built)
            ):
                problems.append(
                    Problem(
                        path=("workflow",),
                        message=f"{step.id} is given a program, language or entry that differs by "
                        "run, but tells its compile once for every run. Give it one the same for "
                        "every run.",
                    )
                )
        return problems

    def _own_source(self, given: Mapping[str, Any]) -> bool:
        found = _references_in([given.get(key) for key in BUILT])
        return PROGRAM in given and all(
            each.kind == "workflow"
            or (each.kind == "inputs" and each.name not in self.contestant | self.repeated)
            for each in found
        )

    def _build(
        self, step: str, exec_: PrimitiveDeclaration, inputs: Inputs, value: str | None
    ) -> None:
        """`step`, which compiles the `program` of `inputs` and runs nothing."""
        named = {"value": {"name": value}} if value is not None else {}
        inputs = {SOURCE if name == PROGRAM else name: each for name, each in inputs.items()}
        stepped, self.program_steps[step] = save_build(exec_, inputs, **named)
        assert stepped.limits is not None
        numbers, _ = self._limit_values(stepped, inputs, {})
        self.bound[(step, None)] = _Bound(inputs, [], None, stepped.item_limits(numbers))
        self.raising[step] = []
        self.once_ms[step] = stepped.limits.once_time_ms or 0

    def programs(self, exec_: PrimitiveDeclaration) -> list[Problem]:
        """The two steps of each value's `exec` program: `build-<value>`,
        compiling the folder at the save, and `exec-<value>`, compiling it
        again, from the machine's cache when it can, and running it on the
        JSON file of its group's runs (`RUNS_FILE`).
        """
        problems: list[Problem] = []
        for name, program in self.task.programs.items():
            ids = self.task.groups[program.group]
            taken = [
                step
                for step in (f"build-{name}", f"exec-{name}")
                if step in self.classes or step in self.program_steps
            ]
            if taken:
                has = (
                    f"The workflow has a step called {taken[0]}"
                    if taken[0] in self.classes
                    else f"The check that a workflow step's source compiles is called {taken[0]}"
                )
                problems.append(
                    Problem(
                        path=("scoring", "values", name),
                        message=f"{has}, the name {name}'s program step takes. Rename the value "
                        "or the step.",
                    )
                )
                continue
            source: Inputs = {
                PROGRAM: Several((TaskFile(program.folder),)),
                "language": Plain(program.language),
            }
            self._build(f"build-{name}", exec_, source, name)
            limited: dict[str, int | Decimal] = {"memory_limit": program.memory_limit}
            if program.time_limit is not None:
                limited["cpu_time_limit"] = program.time_limit
            inputs: Inputs = {
                **source,
                "data": NamedFiles({RUNS_FILE: RunsFile(tuple(ids))}),
                "manifest": TaskFile(program.manifest),
                **{name: Plain(limit) for name, limit in limited.items()},
            }
            run = exec_.for_step(inputs)
            assert run.limits is not None
            limits = run.item_limits(self._limit_values(run, inputs, {})[0])
            kb = PROGRAM_MB * 1024 + _pages(self.task_files[program.manifest].size)
            least = math.ceil(Decimal(program.memory_limit) + Decimal(kb) / 1024) + exec_room_mb()
            limits["memory_mb"] = max(limits["memory_mb"] + math.ceil(kb / 1024), least)
            self.bound[(f"exec-{name}", None)] = _Bound(inputs, [], None, limits)
            self.raising[f"exec-{name}"] = []
            self.once_ms[f"exec-{name}"] = run.limits.once_time_ms or 0
            self.program_steps[f"exec-{name}"] = RunStep.model_validate(
                {
                    "class": "grading_once",
                    "cache": run.cache,
                    "boxes": 1,
                    "outputs": {**_declared(run), program.report: Type.NUMBER.value},
                    "words": _outcome_words(run.outputs),
                    "value": {"name": name, "report": program.report},
                    "inputs": inputs,
                }
            )
        return problems

    # Pipelines

    def pipelines(self) -> dict[PipelineKind, tuple[PipelineStep, ...]]:
        """The pipelines: the save's builds, the grading's, one line over
        every run in the task's order, and the score run's value programs,
        which read the runs a grading gave.
        """
        runs = tuple(run.id for run in self.task.runs)
        builds = tuple(
            PipelineStep(step=step, limits=self._limits(step, None))
            for step, made in self.program_steps.items()
            if made.value is None or made.value.report is None
        )
        scores = tuple(
            PipelineStep(step=step, limits=self._limits(step, None))
            for step, made in self.program_steps.items()
            if made.value is not None and made.value.report is not None
        )
        return {
            **({"save": builds} if builds else {}),
            "grading": self._grading(runs),
            **({"score": scores} if scores else {}),
        }

    def whole(self) -> tuple[PipelineStep, ...]:
        """Every step graded per submission laid out as one pipeline over
        every run in the task's order: a check's grading, done in the save's
        pipeline (`_check_copies`)."""
        return self._grading(tuple(run.id for run in self.task.runs))

    def _grading(self, runs: tuple[str, ...]) -> tuple[PipelineStep, ...]:
        return self._pipeline(
            [
                (step.id, None if self.classes[step.id] == "grading_once" else runs)
                for step in self.workflow.steps
            ]
        )

    def _once_outcomes(self, step_id: str) -> tuple[str, ...]:
        outcome = self.checked.steps[step_id].declaration.outputs.get("outcome")
        return outcome.once_outcomes if outcome is not None else ()

    def _pipeline(self, held: list[tuple[str, tuple[str, ...] | None]]) -> tuple[PipelineStep, ...]:
        """The steps of one pipeline in the workflow's order, which they run
        in: a step reads only the steps before it.
        """
        return tuple(
            PipelineStep(
                step=step_id,
                runs=runs,
                limits=self._limits(step_id, runs),
                memory_by=self._memory_by(step_id, runs),
            )
            for step_id, runs in held
        )

    def _limits(self, step_id: str, runs: tuple[str, ...] | None) -> StepLimits:
        """A container's limits over the runs it holds: time summed, with
        what the step takes once before them added once, the rest the most
        of any run.
        """
        items = [self.bound[(step_id, run)].limits for run in (runs or (None,))]
        limits = {
            name: sum(item[name] for item in items)
            if name in BATCH_SCALED
            else max(item[name] for item in items)
            for name in LIMIT_NAMES
        }
        limits["time_ms"] += self.once_ms.get(step_id, 0)
        return StepLimits(**limits)

    def _memory_by(self, step_id: str, runs: tuple[str, ...] | None) -> dict[str, dict[str, int]]:
        items = [self.bound[(step_id, run)] for run in (runs or (None,))]
        names = dict.fromkeys(name for item in items for name in item.memory_by)
        return {
            name: {
                option: max(
                    item.memory_by[name][option]
                    if name in item.memory_by
                    else item.limits["memory_mb"]
                    for item in items
                )
                for option in self.task.contestant[name].offered
            }
            for name in names
        }

    def fit(self, pipelines: Mapping[PipelineKind, Sequence[PipelineStep]]) -> list[Problem]:
        """Each pipeline within the run ceiling, refused at the runs when too
        many for any time limit, else at what raises its longest step's time.
        """
        problems: list[Problem] = []
        ceiling = WALL_CEILING.total_seconds()
        for kind, steps in pipelines.items():
            total = wall_of([step.limits.time_ms for step in steps])
            if total <= ceiling:
                continue
            count = max(len(step.runs or ()) for step in steps)
            least_ms, most = self._runs_fitting(steps)
            if 0 < most < count:
                problems.append(
                    Problem(
                        path=("runs",),
                        message=f"{PIPELINE_WORDS[kind]} take {math.ceil(total / 60)} minutes, "
                        f"but a pipeline may take at most {int(ceiling // 60)}. Each run is given "
                        f"at least {least_ms / 1000:g} seconds, however low its time limit, so "
                        f"at most {most} of these {count} runs fit. Give fewer runs.",
                    )
                )
                continue
            longest = max(steps, key=lambda step: step.limits.time_ms)
            raised = [name for step in (longest, *steps) for name in self.raising[step.step]]
            problems.append(
                Problem(
                    path=self._where(raised[0]) if raised else ("workflow",),
                    message=f"{PIPELINE_WORDS[kind]} take {math.ceil(total / 60)} minutes, but a "
                    f"pipeline may take at most {int(ceiling // 60)}. The longest, "
                    f"{longest.step}, takes {math.ceil(longest.limits.time_ms / 60_000)}.",
                )
            )
        return problems

    def _runs_fitting(self, steps: Sequence[PipelineStep]) -> tuple[int, int]:
        """The least time a run's steps are given, and how many runs fit in a
        pipeline when each is given that.
        """
        least_ms = 0
        fixed: list[int] = []
        for step in steps:
            if step.runs is None:
                fixed.append(step.limits.time_ms)
                continue
            limits = self.checked.steps[step.step].declaration.limits
            assert limits is not None
            least_ms += limits.time_ms
            fixed.append(self.once_ms[step.step])
        room_ms = (WALL_CEILING.total_seconds() - wall_of(fixed)) * 1000
        return least_ms, int(room_ms // least_ms) if least_ms else 0

    def _where(self, name: str) -> Path:
        if name in self.definition.inputs:
            return ("inputs", name)
        if name in self.definition.columns:
            return ("runs",)
        return ("inputs",)

    # What only a save refuses, and notes

    def refusals(self) -> list[Problem]:
        """A value or group shown during the contest that reads runs behind
        a tainted step done once per grading, which every run reads.
        `compiled` shown then is refused nothing.
        """
        tainted = next(
            (
                step.id
                for step in self.workflow.steps
                if self.classes[step.id] == "grading_once"
                and self.bound[(step.id, None)].tainted is not None
            ),
            None,
        )
        if tainted is None:
            return []
        problems: list[Problem] = []
        for time, at, entry, runs in self._shown():
            if not runs:
                continue
            chain, beside = self._chain(tainted, None)
            why = "every run reads " + ", which reads ".join(f"`{step}`" for step in chain)
            why += f", which runs the contestant's code beside {_words(beside)}"
            why += _UNSHOWN.format(entry=entry)
            problems.append(
                Problem(
                    path=("scoring", "show", time, *at),
                    message=f"{entry} cannot be shown {SHOWN_WORDS[time]}: {why}. Show "
                    f"{entry} after_deadline instead.",
                )
            )
        return problems

    def notes(self) -> list[str]:
        """For each value or group shown during the contest reading runs
        whose own steps are tainted, that the contestant's code can signal a
        little about the hidden input through it.
        """
        found: list[str] = []
        for _, _, entry, runs in self._shown():
            example = next(
                (
                    (place, run, step.id)
                    for place, run in enumerate(self.task.runs, start=1)
                    if run.id in runs
                    for step in self.workflow.steps
                    if self.classes[step.id] == "grading_per_run"
                    and self.bound[(step.id, run.id)].tainted is not None
                ),
                None,
            )
            if example is None:
                continue
            place, run, step_id = example
            chain, beside = self._chain(step_id, run.id)
            found.append(
                f"{entry} reads runs whose own steps run the contestant's code beside what "
                f"contestants are not shown during the contest, such as `{chain[-1]}` beside "
                f"{_words(beside)} in {run_name(place, key_json(run.key))}, so the "
                f"contestant's code can signal a little about it through what {entry} shows."
            )
        return found

    def _chain(self, step_id: str, run: str | None) -> tuple[list[str], Hidden]:
        chain = [step_id]
        key = run if self.classes[step_id] not in ONCE else None
        tainted = self.bound[(step_id, key)].tainted
        assert tainted is not None
        while isinstance(tainted, Reads):
            step_id = tainted.step
            chain.append(step_id)
            key = run if self.classes[step_id] not in ONCE else None
            tainted = self.bound[(step_id, key)].tainted
            assert tainted is not None
        return chain, tainted.file

    def shown_outputs(self) -> list[Problem]:
        """An output `show` lists under `outputs` that a step gives for each
        run, and a field of a run entry that is an output given once.
        """
        once = {
            name
            for name, report in self.checked.reports.items()
            if self.classes[report.step] in ONCE
            or (report.port is not None and report.port.once is True)
        }
        return [
            Problem(path=("scoring", "show", *at), message=message)
            for at, message in once_problems(self.scoring.show, self.checked.reports, once)
        ]

    def _shown(self) -> Iterable[tuple[str, Path, str, set[str]]]:
        """Each value and run entry showing results that `show` lists during
        the contest, with the runs it reads.
        """
        columns = self.task.columns
        for time in SHOWN_DURING:
            shown = self.scoring.show.moments()[time]
            for index, entry in enumerate(shown.values):
                yield time, ("values", index), entry, self._runs_read(entry)
            for index, each in enumerate(shown.runs):
                if results(each.fields, columns):
                    yield time, ("runs", index), each.of, set(self.task.groups.get(each.of, ()))

    def _runs_read(self, entry: str) -> set[str]:
        if entry in self.task.values.reads:
            groups = self.task.values.through(entry).groups
            return {run for group in groups for run in self.task.groups.get(group, ())}
        return set()

    # The plan's parts

    def run_steps(self) -> dict[str, RunStep]:
        steps: dict[str, RunStep] = {}
        for step in self.workflow.steps:
            resolved = self.checked.steps[step.id]
            declaration = resolved.declaration
            kind = self.classes[step.id]
            outputs = {**resolved.outputs, **self.task.manifest_outputs.get(step.id, {})}
            common: dict[str, Any] = {
                "class": kind,
                "cache": declaration.cache,
                "boxes": len(resolved.programs) or 1,
                "outputs": {
                    f"{name}?" if port.optional else name: port.type.value
                    for name, port in outputs.items()
                },
                "words": self._words_of(step.id),
                "compiled": True if step.id in self.compiling else None,
            }
            if kind in ONCE:
                bound = self.bound[(step.id, None)]
                steps[step.id] = RunStep.model_validate(
                    {**common, "inputs": bound.inputs, "tainted": bound.tainted}
                )
            else:
                common["once_outputs"] = (
                    tuple(name for name, port in resolved.outputs.items() if port.once is True)
                    or None
                )
                common["once_outcomes"] = self._once_outcomes(step.id) or None
                items = {
                    run.id: Item.model_validate(
                        {
                            "inputs": self.bound[(step.id, run.id)].inputs,
                            "tainted": self.bound[(step.id, run.id)].tainted,
                        }
                    )
                    for run in self.task.runs
                }
                steps[step.id] = RunStep.model_validate({**common, "items": items})
        return {**steps, **self.program_steps}

    def contestant_entries(self) -> dict[str, ContestantEntry]:
        return {
            name: ContestantEntry(
                type=each.type,
                options=each.options,
                parts=each.parts,
                max_size=self._largest(name) or None,
                part_details=self._part_details(name),
            )
            for name, each in sorted(self.task.contestant.items())
        }

    def reports(self) -> dict[str, ReportEntry]:
        found: dict[str, ReportEntry] = {}
        for name, report in self.checked.reports.items():
            port = report.port
            resolved = port
            if resolved is None:
                key = f"{report.program}.{report.output}" if report.program else report.output
                resolved = self.task.manifest_outputs.get(report.step, {}).get(key)
            if resolved is not None and resolved.type not in COLUMN_TYPES:
                continue
            number = resolved is not None and resolved.type is Type.NUMBER
            found[name] = ReportEntry(
                step=report.step,
                output=f"{report.program}.{report.output}" if report.program else report.output,
                better=resolved.better if number and resolved is not None else None,
                at_least=resolved.at_least if number and resolved is not None else None,
                at_most=resolved.at_most if number and resolved is not None else None,
                outcomes=resolved.outcomes if resolved is not None else None,
            )
        return found

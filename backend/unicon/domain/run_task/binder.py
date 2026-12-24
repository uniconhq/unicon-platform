from collections.abc import Collection, Mapping, Sequence
from decimal import Decimal
from typing import Any

from unicon.domain.blocks.catalogue import ALL, EXEC, EXEC_MEMORY_LIMIT, SHOWN_FACTS
from unicon.domain.blocks.check import ValuesCheck, check_names, check_values
from unicon.domain.blocks.evaluate import blocks_in
from unicon.domain.checks import TaskCheck
from unicon.domain.content import has_path
from unicon.domain.definitions import (
    CONTESTANT,
    DEFAULT_MAX_SIZE,
    Form,
    Part,
    TaskDefinition,
    form_limits,
    form_problems,
    unicon_writes,
)
from unicon.domain.port_values import scalar_to_text, type_in_words
from unicon.domain.primitives import Port
from unicon.domain.program_manifest import PROGRAM_FILE, exec_own_names, parse_program
from unicon.domain.run_task.models import ContestantInput, ProgramValue, Run
from unicon.domain.run_task.records import MOST_RUNS
from unicon.domain.run_task.show_rules import (
    ShowNames,
    _compiled_later,
    canonical,
    holds,
    run_id_of,
    show_problems,
)
from unicon.domain.run_task.task_helpers import (
    _contestant_form,
    _described,
    _read_manifest,
    _unicons,
    _value_problem,
)
from unicon.domain.run_workflow import (
    COLUMN_TYPES,
    InputManifest,
    Program,
    ResolvedReport,
    RunWorkflowCheck,
    TimeLimitOrder,
    WallLimit,
    value_ports,
)
from unicon.domain.types import FILES, Type
from unicon.domain.workflow_definition import (
    RunInput,
    RunWorkflow,
)
from unicon.domain.yaml_models import InvalidDefinition, Path, Problem, is_number, path_text


def manifest_inputs(checked: RunWorkflowCheck) -> set[str]:
    """Their `program.yaml` is read by the task's save."""
    return {
        program.manifest.input
        for step in checked.steps.values()
        for program in (step.program, *step.programs.values())
        if isinstance(program.manifest, InputManifest)
    }


class _Binder:
    def __init__(
        self,
        definition: TaskDefinition,
        workflow: RunWorkflow,
        checked: RunWorkflowCheck,
        paths: Collection[str],
    ) -> None:
        self.task = definition
        self.workflow = workflow
        self.checked = checked
        self.paths = paths
        self.problems: list[Problem] = []
        self.refused: list[Problem] = []
        self.settings: dict[str, object] = {}
        self.contestant: dict[str, ContestantInput] = {}
        self.where: dict[str, Path] = {}
        self.repeated: dict[str, list[object]] = {}
        """Each input set for each run, with its values in the runs' order."""
        self.ids: dict[str, str] = {}

    def refuse(self, at: Path, message: str) -> None:
        self.problems.append(Problem(path=at, message=message))

    def refuse_at_save(self, at: Path, message: str) -> None:
        self.refused.append(Problem(path=at, message=message))

    # inputs

    def bind(self) -> None:
        declared = self.workflow.inputs
        for name, given in self.task.inputs.items():
            at: Path = ("inputs", name)
            wanted = declared.get(name)
            if wanted is None:
                self.refuse(
                    at, f"The workflow {self.task.workflow} has no input called {name}. Remove it."
                )
                continue
            self.where[name] = at
            form = _contestant_form(given)
            if isinstance(form, dict):
                self._contestant(at, name, wanted, form)
                continue
            if form is not None:
                self.refuse(
                    (*at, CONTESTANT),
                    "Give the form details as settings, such as {contestant: {label: Your "
                    "solution}}, or write contestant alone.",
                )
                continue
            problem = _value_problem(wanted, given, self.paths)
            if problem is not None:
                self.refuse(at, problem)
            else:
                self.settings[name] = given
        self._per_run()
        for name, wanted in declared.items():
            if name not in self.where and not wanted.optional:
                self.refuse(
                    ("inputs", name),
                    f"Give this input {_described(wanted.type)}, make it the contestant's with "
                    f"{name}: contestant, or give it in each run.",
                )
        if not self.contestant and not self.problems:
            self.refuse(
                ("inputs",),
                "No input is the contestant's, so there is nothing to submit. Make one the "
                "contestant's, such as code: contestant.",
            )

    def _contestant(
        self,
        at: Path,
        name: str,
        wanted: RunInput,
        form: Mapping[str, Any],
    ) -> None:
        problems = form_problems(form, wanted.type.value, wanted.options)
        for path, message in problems:
            self.refuse((*at, CONTESTANT, *path), message)
        details = Form() if problems else Form.model_validate(form)
        for path, message in form_limits(details):
            self.refuse_at_save((*at, CONTESTANT, *path), message)
        parts = details.parts or []
        # A form refused still counts its parts, so the runs are checked against them.
        given = form.get("parts")
        count = len(given) if problems and isinstance(given, list) else len(parts)
        self.contestant[name] = ContestantInput(
            name,
            wanted.type,
            wanted.options,
            details,
            count or None,
            _part_details(details) if parts else None,
        )

    def _per_run(self) -> None:
        declared = self.workflow.inputs
        rows = self.task.runs
        for name in self.task.columns:
            first = next(index for index, row in enumerate(rows) if name in row)
            at: Path = ("runs", first, name)
            wanted = declared.get(name)
            if wanted is None:
                self.refuse(at, f"The workflow {self.task.workflow} has no input called {name}.")
                continue
            contestant = self.contestant.get(name)
            if contestant is not None:
                self._parts_run(name, contestant)
                continue
            if name in self.where:
                self.refuse(
                    at,
                    f"{name} is already filled at {path_text(self.where[name])}, and each "
                    "input is filled once: in inputs, or in each run.",
                )
                continue
            self.where[name] = at
            values = [row.get(name) for row in rows]
            for index, value in enumerate(values):
                problem = _value_problem(wanted, value, self.paths)
                if problem is not None:
                    self.refuse(("runs", index, name), problem)
            self.repeated[name] = values
        for name, contestant in self.contestant.items():
            if contestant.parts and name not in self.task.columns:
                self.refuse(
                    ("inputs", name, CONTESTANT, "parts"),
                    f"No run takes a part of {name}. Give each run the part it takes, such as "
                    f"{name}: 1.",
                )

    def _parts_run(self, name: str, contestant: ContestantInput) -> None:
        if not contestant.parts:
            first = next(index for index, row in enumerate(self.task.runs) if name in row)
            self.refuse(
                ("runs", first, name),
                f"{name} is the contestant's and given once, so no run names it. List its parts "
                "under its form to give it in parts.",
            )
            return
        run: set[int] = set()
        refused = False
        for index, row in enumerate(self.task.runs):
            value = row.get(name)
            if _part_number(value, contestant.parts):
                assert isinstance(value, int)
                run.add(value)
            else:
                refused = True
                self.refuse(
                    ("runs", index, name),
                    f"Give the number of one of {name}'s parts, 1 to {contestant.parts}.",
                )
        for number in range(1, contestant.parts + 1):
            if number not in run and not refused:
                self.refuse(
                    ("inputs", name, CONTESTANT, "parts", number - 1),
                    f"No run takes part {number} of {name}. Give it a run, or remove it.",
                )

    def unicon_files(self, checks: Sequence[TaskCheck]) -> None:
        """Refused only at a save, so a task already live is still graded."""
        named: list[tuple[Path, object]] = [
            (self.where[name], given) for name, given in self.settings.items() if self._files(name)
        ]
        for name, values in self.repeated.items():
            if self._files(name):
                named += [(("runs", index, name), given) for index, given in enumerate(values)]
        for check in checks:
            for name, submitted in check.given.items():
                at: Path = ("checks", check.index - 1, "submit", name)
                named += [(at, path) for path in submitted.paths]
        for at, path in named:
            # One not there is refused already.
            if isinstance(path, str) and unicon_writes(path) and has_path(self.paths, path):
                self.refuse_at_save(at, _unicons(path))

    def _files(self, name: str) -> bool:
        return self.workflow.inputs[name].type in FILES

    # the runs

    def make_runs(self) -> list[Run]:
        """One run of an empty key for a task that lists none; none while an
        entry is refused."""
        if self.problems:
            return []
        rows = self.task.runs
        if len(rows) > MOST_RUNS:
            self.refuse_at_save(
                ("runs",),
                f"These are {len(rows)} runs, and a task can have at most {MOST_RUNS}. Give "
                "fewer runs.",
            )
        # In the workflow's order, as the request reads back from grade.yml.
        columns = [name for name in self.workflow.inputs if name in self.task.columns]
        seen: dict[str, int] = {}
        runs: list[Run] = []
        for index, row in enumerate(rows or [{}]):
            key = {
                name: Part(row[name]) if name in self.contestant else row[name] for name in columns
            }
            text = canonical(key)
            if text in seen:
                self.refuse(
                    ("runs", index),
                    f"This run is the same as run {seen[text] + 1}, so the two would share a "
                    "key. List each run once.",
                )
            seen.setdefault(text, index)
            runs.append(Run(run_id_of(text), key, False))
        if self.problems:
            return []
        self.ids = {run.canonical: run.id for run in runs}
        return runs

    # groups

    def groups(self, runs: Sequence[Run]) -> dict[str, tuple[str, ...]]:
        found: dict[str, tuple[str, ...]] = {ALL: tuple(run.id for run in runs)}
        scoring = self.task.scoring
        for name, picks in scoring.groups.items():
            at: Path = ("scoring", "groups", name)
            if not picks:
                self.refuse(
                    at,
                    "Pick the group's runs by at least one input set for each run, such as "
                    "input: [1.in].",
                )
                continue
            wanted: dict[str, list[object]] = {}
            for key, given in picks.items():
                values = given if isinstance(given, list) else [given]
                problem = self._pick_problem(key, values)
                if problem is not None:
                    self.refuse((*at, key), problem)
                    continue
                wanted[key] = values
            if len(wanted) != len(picks):
                continue
            held = tuple(run.id for run in runs if holds(wanted, run.key))
            if not held and runs:
                self.refuse(at, "This group holds no run: no run has all of these values.")
            found[name] = held
        return found

    def _pick_problem(self, key: str, values: list[object]) -> str | None:
        contestant = self.contestant.get(key)
        if contestant is not None:
            if not contestant.parts:
                return f"{key} is the contestant's and given once, so it picks no runs."
            if not values or not all(_part_number(each, contestant.parts) for each in values):
                return f"Pick by the number of one of {key}'s parts, 1 to {contestant.parts}."
            return None
        if key not in self.repeated:
            if key in self.workflow.inputs:
                return (
                    f"{key} is not set for each run, so every run has the same {key}, and "
                    "it picks nothing. Pick by an input set for each run."
                )
            return f"No run gives an input called {key}."
        if not values:
            return "Give at least one value."
        for value in values:
            if value is None or isinstance(value, list | dict):
                return "Give each value as text, a number or true or false."
        return None

    # names and values

    def scoring(self, manifests: Mapping[str, bytes]) -> ValuesCheck:
        scoring = self.task.scoring
        for path, message in check_names(scoring.groups, scoring.values):
            self.refuse(("scoring", *path), message)
        columns, texts, words = self._columns(manifests)
        found = check_values(
            scoring.values,
            groups=[*scoring.groups],
            columns=columns,
            keys=self.repeated,
            texts=texts,
            words=words,
        )
        for path, message in found.problems:
            self.refuse(("scoring", *path), message)
        return found

    def _columns(
        self, manifests: Mapping[str, bytes]
    ) -> tuple[dict[str, str | None], set[str], dict[str, tuple[str, ...]]]:
        """Each column of a run, none for a number a fold may read and the
        reason for any other. A step's text output is shown with the run and
        is not among the texts a formula may read.
        """
        columns: dict[str, str | None] = {}
        texts: set[str] = set()
        words: dict[str, tuple[str, ...]] = {}
        for name in [
            *self.repeated,
            *(name for name, each in self.contestant.items() if each.parts),
        ]:
            kind = self.workflow.inputs[name].type
            if name in self.contestant and kind in (Type.NUMBER, Type.TEXT):
                columns[name] = (
                    f"The contestant gives {name} in parts, and a run holds only which part it "
                    f"takes, so a formula cannot read it. Make {name} a file in the workflow, "
                    "have a step's program write what it holds as a number or an outcome, and "
                    "read that output."
                )
            elif kind is Type.NUMBER:
                columns[name] = None
            elif kind is Type.TEXT:
                columns[name] = f"{name} is text, and this reads a number."
                texts.add(name)
            else:
                columns[name] = f"{name} is {type_in_words(kind)}, and blocks read numbers only."
        for name, report in self.checked.reports.items():
            port = report.port or self._deferred_port(report, manifests)
            if port is not None and port.type not in COLUMN_TYPES:
                continue
            if port is None or port.type is Type.NUMBER:
                columns[name] = None
            elif port.type is Type.OUTCOME:
                columns[name] = f"{name} is an outcome, a word, and this reads a number."
                texts.add(name)
                words[name] = tuple(port.outcomes or ())
            else:
                columns[name] = (
                    f"{name} is text, shown with its run, and a formula reads only the text "
                    "of an input set for each run, or an outcome's word."
                )
        return columns, texts, words

    def _deferred_port(self, report: ResolvedReport, manifests: Mapping[str, bytes]) -> Port | None:
        """Read from the first file that declares it; two files that
        disagree are refused at `manifest_types`.
        """
        program = report.made_by
        if program is None or not isinstance(program.manifest, InputManifest):
            return None
        found: dict[str, tuple[str, Port]] = {}
        for path in self._filled_with(program.manifest.input):
            read = _read_manifest(path, manifests, program)
            if read is not None and report.output in read.values:
                value = read.values[report.output]
                port = Port.model_validate({"type": value.type, "outcomes": value.outcomes})
                found.setdefault(value.type, (path, port))
        if not found:
            return None
        return min(found.values(), key=lambda each: each[0])[1]

    def programs(
        self,
        groups: Mapping[str, tuple[str, ...]],
        manifests: Mapping[str, bytes],
        values: ValuesCheck,
    ) -> dict[str, ProgramValue]:
        """A value whose blocks were refused is left out, so each mistake is
        said once.
        """
        scoring = self.task.scoring
        refused = {path[1] for path, _ in values.problems if len(path) > 1 and path[0] == "values"}
        found: dict[str, ProgramValue] = {}
        for name, tree in scoring.values.items():
            nodes = blocks_in(tree, EXEC)
            if name in refused or len(nodes) != 1:
                continue
            node = nodes[0]
            at: Path = ("scoring", "values", name)
            folder, language, over = node.get("program"), node.get("language"), node.get("over")
            group = over.get("runs") if isinstance(over, dict) else None
            if not (
                isinstance(folder, str) and isinstance(language, str) and isinstance(group, str)
            ):
                continue
            if not groups.get(group):
                self.refuse(
                    (*at, "over"),
                    f"{group} holds no runs, so the program would have none to read.",
                )
                continue
            if not has_path(self.paths, folder):
                self.refuse((*at, "program"), f"{folder} is not a folder of the task.")
                continue
            path = f"{folder}{PROGRAM_FILE}"
            text = manifests.get(path)
            if text is None:
                self.refuse(
                    (*at, "program"),
                    f"{folder} holds no {PROGRAM_FILE}, which declares the one number the "
                    "program writes.",
                )
                continue
            try:
                read = parse_program(text, path, own_names=exec_own_names())
            except InvalidDefinition as invalid:
                self.refuse((*at, "program"), f"{path} does not read: {invalid.detail}")
                continue
            if len(read.values) != 1:
                self.refuse(
                    (*at, "program"),
                    f"{path} declares {len(read.values)} values, and a value's program "
                    "writes one number, the value's.",
                )
                continue
            [(report, declared)] = read.values.items()
            if declared.type != "number" or declared.optional or declared.better is None:
                self.refuse(
                    (*at, "program"),
                    f"{path} declares {report} as {declared.type}"
                    f"{', optional' if declared.optional else ''}"
                    f"{'' if declared.better is not None else ', with no better'}. A value's "
                    "program writes one number, never left out, saying which way is better.",
                )
                continue
            time_limit, memory_limit = node.get("time_limit"), node.get("memory_limit")
            if not is_number(time_limit):
                time_limit = None
            if not is_number(memory_limit):
                memory_limit = EXEC_MEMORY_LIMIT
            assert isinstance(time_limit, int | Decimal | None)
            assert isinstance(memory_limit, int | Decimal)
            found[name] = ProgramValue(
                name, folder, language, group, time_limit, memory_limit, report, declared.better
            )
        return found

    # show

    def show(self, manifests: Mapping[str, bytes]) -> None:
        scoring = self.task.scoring
        for at, message in show_problems(scoring.show, self.show_names(manifests)):
            self.refuse(("scoring", "show", *at), message)
        for moment, shown in scoring.show.moments().items():
            for index, name in enumerate(shown.outputs):
                if name in SHOWN_FACTS:
                    problem = _compiled_later(moment, scoring, self.repeated)
                    if problem is not None:
                        self.refuse_at_save(("scoring", "show", moment, "outputs", index), problem)

    def show_names(self, manifests: Mapping[str, bytes]) -> ShowNames:
        outputs: dict[str, bool | None] = {}
        for name, report in self.checked.reports.items():
            port = report.port or self._deferred_port(report, manifests)
            outputs[name] = None if port is None else port.type in COLUMN_TYPES
        scoring = self.task.scoring
        return ShowNames(
            values=frozenset(scoring.values),
            groups=frozenset(scoring.groups),
            settings=frozenset(self.settings),
            contestant=frozenset(self.contestant),
            columns=frozenset(self.repeated),
            outputs=outputs,
        )

    # limits, manifests

    def limits(self, runs: Sequence[Run]) -> None:
        for name, uses in self.checked.uses.items():
            at = self.where.get(name)
            if at is None:
                continue
            if name in self.contestant and any(use.raises_limit for use in uses):
                self.refuse(
                    at, "This value raises a limit, so the task must give it, not the contestant."
                )
        if self.problems:
            return
        for order in self.checked.time_limits:
            self._time_order(order, runs)

    def _time_order(self, order: TimeLimitOrder, runs: Sequence[Run]) -> None:
        for run in runs:
            first, second = (
                self._wall(order.longer_limit, run),
                self._wall(order.shorter_limit, run),
            )
            if first is None or second is None or first[0] > second[0]:
                continue
            blamed = next((origin for origin in (first[1], second[1]) if origin is not None), None)
            at = self.where.get(blamed, ("inputs",)) if blamed is not None else ("inputs",)
            self.refuse_at_save(
                at,
                f"{order.longer} is given a manifest, so it judges, and needs a longer wall "
                f"time limit than {order.shorter}: {scalar_to_text(first[0])} seconds is not "
                "more than "
                f"{scalar_to_text(second[0])}. A wall time limit left out is twice the CPU "
                f"limit and a second, and {order.shorter}'s should run out first.",
            )
            return

    def _wall(self, limit: WallLimit, run: Run) -> tuple[int | Decimal, str | None] | None:
        if isinstance(limit.limit, str):
            found = self._input_number(limit.limit, run)
        else:
            found = limit.limit, None
        return None if found is None else (limit.seconds(found[0]), found[1])

    def _input_number(self, name: str, run: Run) -> tuple[int | Decimal, str | None] | None:
        value = run.key.get(name, self.settings.get(name))
        if not is_number(value):
            return None
        assert isinstance(value, int | Decimal)
        return value, name

    def manifests(self, manifests: Mapping[str, bytes]) -> None:
        contestant = sorted(manifest_inputs(self.checked) & set(self.contestant))
        for name in contestant:
            self.refuse(
                self.where[name],
                f"{name} is a program's manifest, which the save reads to check what reads "
                "its values, so the task must give it, not the contestant.",
            )
        if contestant:
            return
        for deferred in self.checked.deferred:
            step = self.checked.steps.get(deferred.step)
            if step is None:
                continue
            program = step.programs.get(deferred.program) if deferred.program else step.program
            if program is None or not isinstance(program.manifest, InputManifest):
                continue
            name = program.manifest.input
            port = deferred.port
            left_out = name not in self.where and self.workflow.inputs[name].optional
            if left_out and port is not None and not port.optional:
                self.refuse(
                    ("inputs", name),
                    f"The workflow gives {deferred.value}, a value of this file, at "
                    f"{path_text(deferred.path)} to a port that must have it. Give this input a "
                    "file of the task.",
                )
                continue
            for path, at in self._filled_at(name).items():
                read = _read_manifest(path, manifests, program)
                if read is None:
                    self._unread(at, path, manifests, program)
                    continue
                value = read.values.get(deferred.value)
                if value is None:
                    self.refuse(
                        at,
                        f"{path} declares no {deferred.value}, which the workflow reads at "
                        f"{path_text(deferred.path)}.",
                    )
                    continue
                optional = value.optional or deferred.program is not None
                if deferred.port is None:
                    if deferred.unit and value.type != "number":
                        self.refuse(
                            at,
                            f"{path} declares {deferred.value} as "
                            f"{type_in_words(Type(value.type))}, and the workflow gives it a "
                            f"unit at {path_text(deferred.path)}, which only a number takes.",
                        )
                    continue
                wanted = deferred.port.type
                options = deferred.port.options or ()
                extra = sorted(set(value.outcomes or ()) - set(options))
                if wanted is Type.ENUM and value.type != "outcome":
                    self.refuse(
                        at,
                        f"{path} declares {deferred.value} as {type_in_words(Type(value.type))}, "
                        f"and the workflow gives it at {path_text(deferred.path)} to a port "
                        f"that takes one of {', '.join(options)}, which only an outcome can be.",
                    )
                elif wanted is Type.ENUM and extra:
                    self.refuse(
                        at,
                        f"{path} lets {deferred.value} be {', '.join(extra)}, and the workflow "
                        f"gives it at {path_text(deferred.path)} to a port that takes one of "
                        f"{', '.join(options)}.",
                    )
                elif wanted is not Type.ENUM and (
                    value.type == "outcome" or (wanted is Type.NUMBER and value.type != "number")
                ):
                    self.refuse(
                        at,
                        f"{path} declares {deferred.value} as {type_in_words(Type(value.type))}, "
                        f"and the workflow gives it at {path_text(deferred.path)} to a port "
                        f"that takes {type_in_words(wanted)}.",
                    )
                elif optional and not deferred.port.optional:
                    self.refuse(
                        at,
                        f"{path} declares {deferred.value} as optional, so it may be missing, "
                        f"and the workflow gives it at {path_text(deferred.path)} to a port that "
                        "must have it.",
                    )

    def manifest_types(self, manifests: Mapping[str, bytes]) -> None:
        """A value has one type in all the files, whether or not the
        workflow reads it: the step declares each value once, as one output of
        every run.
        """
        for step in self.checked.steps.values():
            for program in [step.program, *step.programs.values()]:
                if not isinstance(program.manifest, InputManifest):
                    continue
                name = program.manifest.input
                writer = program.name or step.id
                types: dict[str, dict[str, str]] = {}
                bounds: dict[str, dict[tuple[str | None, object, object], str]] = {}
                words: dict[str, dict[tuple[tuple[str, str], ...], str]] = {}
                for path in self._filled_with(name):
                    read = _read_manifest(path, manifests, program)
                    for value, each in (read.values if read is not None else {}).items():
                        types.setdefault(value, {}).setdefault(each.type, path)
                        if each.type == "number":
                            bound = (each.better, each.at_least, each.at_most)
                            bounds.setdefault(value, {}).setdefault(bound, path)
                        if each.outcomes is not None:
                            listed = tuple(each.outcomes.items())
                            words.setdefault(value, {}).setdefault(listed, path)
                for value, seen in sorted(types.items()):
                    if len(seen) < 2:
                        continue
                    (one, first), (other, second) = sorted(seen.items(), key=lambda x: x[1])[:2]
                    self.refuse(
                        self.where.get(name, ("inputs", name)),
                        f"{first} declares {value} as {type_in_words(Type(one))} and {second} as "
                        f"{type_in_words(Type(other))}, but step {writer} writes {value} as one "
                        "output of every run. Give it one type in every file.",
                    )
                for value, seen_words in sorted(words.items()):
                    if len(seen_words) < 2:
                        continue
                    first, second = sorted(seen_words.values())[:2]
                    self.refuse(
                        self.where.get(name, ("inputs", name)),
                        f"{first} and {second} list other words or colours for {value}, but "
                        f"step {writer} writes {value} as one output of every run. Give it "
                        "the same outcomes in every file.",
                    )
                for value, seen_bounds in sorted(bounds.items()):
                    if len(seen_bounds) < 2:
                        continue
                    (one_bound, first), (other_bound, second) = sorted(
                        seen_bounds.items(), key=lambda entry: entry[1]
                    )[:2]

                    def in_words(bound: tuple[str | None, object, object]) -> str:
                        labels = ("better", "at least", "at most")
                        return (
                            ", ".join(
                                f"{label} {each}"
                                for label, each in zip(labels, bound, strict=True)
                                if each is not None
                            )
                            or "no bounds"
                        )

                    self.refuse(
                        self.where.get(name, ("inputs", name)),
                        f"{first} gives {value} the bounds {in_words(one_bound)}, and {second} "
                        f"gives it {in_words(other_bound)}, but step {writer} writes {value} as "
                        "one output of every run. Give it the same bounds in every file.",
                    )

    def manifest_outputs(self, manifests: Mapping[str, bytes]) -> dict[str, dict[str, Port]]:
        """Keyed `<program>.<value>` for one of the step's programs. A value
        is optional where the file says so or one of those files leaves it
        out, and every value of one of the step's programs is, read however
        the program ended; the step's own program's are not.
        """
        found: dict[str, dict[str, Port]] = {}
        for step in self.checked.steps.values():
            for name, program in [(None, step.program), *step.programs.items()]:
                if not isinstance(program.manifest, InputManifest):
                    continue
                read = [
                    _read_manifest(path, manifests, program)
                    for path in self._filled_with(program.manifest.input)
                ]
                files = [each for each in read if each is not None]
                for each in files:
                    ports = value_ports(each, every_optional=name is not None)
                    for value, port in ports.items():
                        if not all(value in other.values for other in files):
                            port = port.model_copy(update={"optional": True})
                        key = f"{name}.{value}" if name is not None else value
                        found.setdefault(step.id, {}).setdefault(key, port)
        return found

    def _unread(
        self, at: Path, path: str, manifests: Mapping[str, bytes], program: Program
    ) -> None:
        text = manifests.get(path)
        if text is None:
            self.refuse(at, f"{path} is not a file of the task, so its manifest cannot be read.")
            return
        assert program.manifest is not None
        try:
            parse_program(text, path, own_names=program.manifest.own_names)
        except InvalidDefinition as invalid:
            for problem in invalid.errors:
                where = f", at {path_text(problem['path'])}" if problem["path"] else ""
                self.refuse(at, f"{path}{where}: {problem['message']}")

    def _filled_with(self, name: str) -> list[str]:
        return sorted(self._filled_at(name))

    def _filled_at(self, name: str) -> dict[str, Path]:
        """At the place a problem with it is shown, so a bad file given in
        one run lands on that run's row."""
        value = self.settings.get(name)
        if isinstance(value, str):
            return {value: self.where.get(name, ("inputs", name))}
        found: dict[str, Path] = {}
        for index, each in enumerate(self.repeated.get(name, [])):
            if isinstance(each, str):
                found.setdefault(each, ("runs", index, name))
        return dict(sorted(found.items()))

    # what the contestant could set

    def self_reported(self) -> dict[str, frozenset[str]]:
        contestant = frozenset(self.contestant)
        marks: dict[str, frozenset[str]] = {}
        for name, report in self.checked.reports.items():
            if reached := report.self_reported_by & contestant:
                marks[name] = reached
        return marks

    def shared_box(self) -> bool:
        contestant = frozenset(self.contestant)
        return any(
            program.manifest is not None and bool(program.controlled_by & contestant)
            for step in self.checked.steps.values()
            for program in (step.program, *step.programs.values())
        )

    # the contestant's inputs once anyone has submitted

    def contestant_kept(self, previous: Mapping[str, ContestantInput]) -> None:
        for name in sorted(previous.keys() | self.contestant.keys()):
            then, given = previous.get(name), self.contestant.get(name)
            at = self.where.get(name, ("inputs",))
            if then is None:
                said = f"{name} was not the contestant's"
            elif given is None:
                said = f"{name} was the contestant's"
            elif then.type != given.type:
                said = f"{name} was {type_in_words(then.type)}"
            elif (then.parts is None) == (given.parts is None):
                continue  # more or fewer parts keeps each part's layout
            elif then.parts is None:
                said = f"{name} was given once"
            else:
                said = f"{name} was given in {then.parts} parts"
            self.refuse(
                at,
                f"{said}, and contestants have submitted, so which inputs are theirs, and of what "
                "type, cannot change.",
            )


def _part_details(form: Form) -> tuple[tuple[str | None, int], ...] | None:
    parts = form.parts or []
    if all(part.title is None and part.max_size is None for part in parts):
        return None
    default = form.max_size if form.max_size is not None else DEFAULT_MAX_SIZE
    return tuple(
        (part.title, part.max_size if part.max_size is not None else default) for part in parts
    )


def _part_number(value: object, parts: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= parts

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from unicon.domain.blocks.catalogue import EXEC
from unicon.domain.blocks.check import ValuesCheck
from unicon.domain.blocks.numbers import Better
from unicon.domain.checks import TaskCheck
from unicon.domain.definitions import AFTER_RELEASE, ALWAYS, Form, Part, ShowTimes
from unicon.domain.primitives import Port
from unicon.domain.program_manifest import PROGRAM_FILE
from unicon.domain.run_task.show_rules import canonical, listed, picks, results, shown_when
from unicon.domain.run_task.task_helpers import (
    _value_words,
)
from unicon.domain.types import Type
from unicon.domain.yaml_models import Problem, joined


@dataclass(frozen=True, slots=True)
class Run:
    """`early` is whether it is early before any release."""

    id: str
    key: Mapping[str, object]
    early: bool

    @property
    def canonical(self) -> str:
        """The same for the same key in any version."""
        return canonical(self.key)

    @property
    def label(self) -> str:
        """The key in words, "input parts/1.in, route Part 1"."""
        return ", ".join(f"{name} {_value_words(value)}" for name, value in self.key.items())


@dataclass(frozen=True, slots=True)
class ContestantInput:
    """`parts` is none when given once."""

    id: str
    type: Type
    options: tuple[str, ...] | None
    form: Form
    parts: int | None = None
    part_details: tuple[tuple[str | None, int], ...] | None = None

    @property
    def offered(self) -> tuple[str, ...]:
        return self.form.options if self.form.options is not None else (self.options or ())


@dataclass(frozen=True, slots=True)
class ProgramValue:
    """A value its `exec` block's program works out. `time_limit` is in
    seconds, `memory_limit` in megabytes; `report` is the one number value
    its `program.yaml` declares.
    """

    value: str
    folder: str
    language: str
    group: str
    time_limit: int | Decimal | None
    memory_limit: int | Decimal
    report: str
    better: Better

    @property
    def manifest(self) -> str:
        return f"{self.folder}{PROGRAM_FILE}"


@dataclass(frozen=True, slots=True)
class RunTask:
    """A task as its save checked it. `ids` is the id of every key it has
    had. `shared_box` is whether the contestant's code runs in the same box as
    a program given the organiser's manifest.
    """

    runs: tuple[Run, ...]
    groups: Mapping[str, tuple[str, ...]]
    values: ValuesCheck
    show: ShowTimes
    contestant: Mapping[str, ContestantInput]
    settings: Mapping[str, object]
    self_reported: Mapping[str, frozenset[str]]
    ids: Mapping[str, str] = field(default_factory=dict)
    manifest_outputs: Mapping[str, Mapping[str, Port]] = field(default_factory=dict)
    programs: Mapping[str, ProgramValue] = field(default_factory=dict)
    checks: tuple[TaskCheck, ...] = ()
    shared_box: bool = False

    @property
    def columns(self) -> frozenset[str]:
        """The contestant's inputs given in parts are not among them."""
        if not self.runs:
            return frozenset()
        return frozenset(
            name for name, value in self.runs[0].key.items() if not isinstance(value, Part)
        )

    def during(self, *, released: bool = False) -> tuple[str, ...]:
        return (ALWAYS, AFTER_RELEASE) if released else (ALWAYS,)

    def early(self, *, released: bool = False) -> frozenset[str]:
        """A run entry showing only the runs' inputs makes none early."""
        moments = self.during(released=released)
        groups: set[str] = set()
        for of, fields in picks(self.show, moments).items():
            if results(fields, self.columns):
                groups.add(of)
        for name in listed(self.show, "values", moments):
            if name in self.values.reads:
                groups |= self.values.through(name).groups
        return frozenset(run for group in groups for run in self.groups.get(group, ()))

    def self_reported_values(self) -> frozenset[str]:
        """A program reading their runs whole counts as reading one."""
        return frozenset(
            name
            for name in self.values.reads
            if any(column in self.self_reported for _, column in self.values.through(name).columns)
            or (EXEC in self.values.through(name).blocks and bool(self.self_reported))
        )

    def runs_of(self, name: str) -> frozenset[str] | None:
        if name in self.groups:
            return frozenset(self.groups[name])
        if name in self.values.reads:
            through = self.values.through(name).groups
            return frozenset(run for group in through for run in self.groups.get(group, ()))
        return None

    def release_notes(self) -> list[str]:
        shown = {
            of: frozenset(moment for each in fields.values() for moment in each)
            for of, fields in picks(self.show).items()
            if results(fields, self.columns)
        }
        found: list[str] = []
        for name in self.show.after_release.values:
            read = self.runs_of(name)
            if not read:
                continue
            for of, moments in shown.items():
                sooner = moments - {AFTER_RELEASE}
                runs = self.groups.get(of, ())
                if sooner and read & set(runs):
                    found.append(
                        f"{of}, shown {shown_when(sooner)}, holds runs {name} reads, so "
                        f"contestants see those runs before a release shows {name}."
                    )
        return found

    def runs_read(self) -> dict[str, frozenset[str]]:
        """The runs each value shown during the contest reads, which a later
        save may not shrink once shown."""
        found: dict[str, frozenset[str]] = {}
        for entry in listed(self.show, "values", self.during(released=True)):
            runs = self.runs_of(entry)
            if runs is not None:
                found[entry] = runs
        return found

    def self_reported_shown(self) -> frozenset[str]:
        shown = listed(self.show, "values")
        return frozenset(name for name in self.self_reported_values() if name in shown)

    def showing(self, show: ShowTimes) -> RunTask:
        """The task with `show` for its own, which changes which runs are early."""
        task = replace(self, show=show)
        early = task.early()
        return replace(task, runs=tuple(Run(run.id, run.key, run.id in early) for run in self.runs))


@dataclass(frozen=True, slots=True)
class RunTaskCheck:
    """`refused` as for a plan (`RunPlanCheck`)."""

    problems: list[Problem]
    task: RunTask | None
    refused: list[Problem] = field(default_factory=list)


def self_reported_question(task: RunTask, previous: RunTask | None) -> str | None:
    """What a save asks before it publishes `task` when a column the contestant
    could set is new, or set through other inputs than under `previous`, the
    live publication's task, or when a value reading such a column is
    new or newly listed in `show`, so it asks once per version that changes
    one.
    """
    then = previous.self_reported if previous is not None else {}
    moved = sorted(name for name, inputs in task.self_reported.items() if then.get(name) != inputs)
    values = sorted(task.self_reported_values())
    if previous is not None and not moved:
        fresh = sorted(
            (task.self_reported_values() - previous.self_reported_values())
            | (task.self_reported_shown() - previous.self_reported_shown())
        )
        if not fresh:
            return None
        columns = sorted(task.self_reported)
        inputs = sorted({each for name in columns for each in task.self_reported[name]})
        one = len(fresh) == 1
        return (
            f"{joined(fresh)} {'reads' if one else 'read'} {joined(columns)}, which what "
            f"the contestant gives as {joined(inputs)} could set, and {'is' if one else 'are'} "
            f"new or newly shown, so {'it is' if one else 'they are'} self-reported: contestants "
            f"could give themselves any result there.{_shared(task)} Confirm the task means it."
        )
    if not moved:
        return None
    inputs = sorted({each for name in moved for each in task.self_reported[name]})
    one = len(moved) == 1
    said = (
        f"What the contestant gives as {joined(inputs)} could set {joined(moved)}, so "
        f"{'it is' if one else 'they are'} self-reported"
    )
    if values:
        said += (
            f", as {'is' if len(values) == 1 else 'are'} {joined(values)}, reading "
            f"{'it' if one else 'them'}"
        )
    return (
        f"{said}: contestants could give themselves any result there.{_shared(task)} Confirm the "
        "task means it."
    )


def _shared(task: RunTask) -> str:
    if not task.shared_box:
        return ""
    return (
        " The contestant's code runs in the same box as the organiser's files, so it can read "
        "them and change the results."
    )

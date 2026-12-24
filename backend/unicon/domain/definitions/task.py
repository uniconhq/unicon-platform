from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any

from pydantic import Field, model_validator

from unicon.domain.content import in_ci_folder
from unicon.domain.definitions.basics import TASK_FILE, Count, Seconds
from unicon.domain.environment import LOCK_FILE, Environment
from unicon.domain.uploads import ATTRIBUTES_FILE
from unicon.domain.workflow_definition import Ref
from unicon.domain.yaml_models import Line, Model, Number, Options, Problems, Size, parse_size


def unicon_writes(path: str) -> bool:
    """Whether Unicon writes the task's file or folder at `path`. No person
    changes one, and no step reads one."""
    return path in (TASK_FILE, LOCK_FILE, ATTRIBUTES_FILE) or in_ci_folder(path)


class Rate(Model):
    """At most `count` submissions in any window of `per` seconds."""

    count: Count
    per: Seconds

    @property
    def window(self) -> timedelta:
        return timedelta(seconds=self.per)


DEFAULT_SUBMISSIONS = 50
DEFAULT_RATE = Rate(count=1, per=30)


class Submissions(Model):
    max: Count = DEFAULT_SUBMISSIONS
    rate: Rate = DEFAULT_RATE


DEFAULT_MAX_SIZE = parse_size("10MB")
FILE_CEILING = parse_size("2GB")
"""Unicon's ceiling on a contestant input's `max_size`, whatever a task asks.
nginx's upload door, at 2g, matches it, so a task allowing more would only
promise what the door then refuses."""
SUBMISSION_CEILING = parse_size("2GB")
"""No submission passes through the platform's memory, so this bounds the
disk one person's submissions take in the store every contest shares.
Raising it costs disk and nothing else."""


class Form(Model):
    label: Line | None = None
    default: Any = None
    min: Number | None = None
    max: Number | None = None
    options: Options | None = None
    max_size: Size | None = None
    parts: list[PartForm] | None = Field(default=None, min_length=1)


CONTESTANT = "contestant"


def _row_value_problem(value: object) -> str | None:
    if value is None or isinstance(value, list | dict):
        return (
            "Give text, a number, true or false, a file or folder in the task, or a part's "
            "number, not a list, a set of settings or nothing."
        )
    return None


@dataclass(frozen=True, slots=True)
class Part:
    number: int

    def __str__(self) -> str:
        return f"Part {self.number}"


class PartForm(Model):
    title: Line | None = None
    max_size: Size | None = None


Name = Annotated[str, Field(min_length=1)]

ALWAYS = "always"
AFTER_DEADLINE = "after_deadline"
AFTER_RELEASE = "after_release"
"""The two later moments are not ordered against each other, since a
release may come before the deadline."""


class ShownRuns(Model):
    of: Name
    fields: list[Name] = Field(min_length=1)


class Shown(Model):
    """Nothing is shown unless it is named here."""

    values: list[Name] = Field(default_factory=list)
    inputs: list[Name] = Field(default_factory=list)
    outputs: list[Name] = Field(default_factory=list)
    runs: list[ShownRuns] = Field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.values or self.inputs or self.outputs or self.runs)


class ShowTimes(Model):
    """`always` is as soon as a grading ends and, for inputs, whenever the
    statement is visible. A contestant sees the lists of every moment that
    has come.
    """

    always: Shown = Shown()
    after_deadline: Shown = Shown()
    after_release: Shown = Shown()

    def moments(self) -> dict[str, Shown]:
        return {
            ALWAYS: self.always,
            AFTER_DEADLINE: self.after_deadline,
            AFTER_RELEASE: self.after_release,
        }


class Scoring(Model):
    """What each value reads is checked against the task's runs and the
    workflow's columns at the save (`unicon.domain.run_task`).
    """

    groups: dict[str, dict[str, Any]] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)
    show: ShowTimes = ShowTimes()


class Check(Model):
    """A made-up submission, `submit`, giving each contestant input by its
    name, a list in part order for one given in parts; and what it must
    get, `expect`: a number or text for each value named.
    """

    submit: dict[str, Any] = Field(default_factory=dict)
    expect: dict[str, Any] = Field(min_length=1)


class TaskDefinition(Model):
    """`cores` and `disk`, in GB, are what its machines need at least: none
    asks for the most boxes one item of a step uses at once, and for no
    disk.
    """

    name: Line
    workflow: Ref
    environment: Environment | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    runs: list[dict[str, Any]] = Field(default_factory=list)
    scoring: Scoring
    checks: list[Check] = Field(default_factory=list)
    submissions: Submissions = Submissions()
    cores: Count | None = None
    disk: Count | None = None

    @model_validator(mode="after")
    def _check_runs(self) -> TaskDefinition:
        problems = Problems()
        columns = self.columns
        for index, row in enumerate(self.runs):
            for name in columns:
                if name not in row:
                    problems.add(
                        ("runs", index),
                        f"This run gives no value for {name}, and every run gives the same inputs.",
                    )
            for name, value in row.items():
                if (problem := _row_value_problem(value)) is not None:
                    problems.add(("runs", index, name), problem)
        problems.raise_any()
        return self

    @property
    def columns(self) -> list[str]:
        return list(dict.fromkeys(name for row in self.runs for name in row))

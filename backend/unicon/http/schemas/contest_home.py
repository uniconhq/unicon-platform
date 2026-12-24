"""What a signed-in person reads of the contests they may see. `now` on the
home is the server's clock when it was read, so a countdown agrees with the
times the server enforces.
"""

import dataclasses
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, field_validator, model_validator

from unicon.domain import leaderboards
from unicon.domain.definitions import ContestVisibility, State
from unicon.domain.registration import Status
from unicon.domain.submissions import Option
from unicon.http.schemas.contestants import MyEntry
from unicon.http.schemas.exact import Exact, exactly
from unicon.http.schemas.leaderboards import Leaderboard, leaderboard_of
from unicon.http.schemas.submissions import Value
from unicon.services.release import TaskRelease


class ContestNames(BaseModel):
    """A contest by the names of its org and itself."""

    org: str
    contest: str


class ContestSummary(BaseModel):
    """A contest the caller sees, with the status of the caller's contestant,
    null when they are in none.
    """

    where: ContestNames
    name: str
    start: datetime
    end: datetime
    visibility: ContestVisibility
    status: Status | None


class TaskEntry(BaseModel):
    """A task released to the caller, with when it falls due and closes for
    them, their extension on it included.
    """

    name: str
    label: str
    title: str
    release: TaskRelease
    due: datetime | None
    closes: datetime | None


class ContestHome(BaseModel):
    """A contest's home for the caller. `organises` says the caller holds a
    role at the contest, which keeps them from registering; `registration`
    is their registration panel, as `contestants/mine` answers it. `standing`
    is their own row of each leaderboard they read, empty unless they are in
    an approved contestant.
    """

    where: ContestNames
    name: str
    description: str
    start: datetime
    end: datetime
    state: State
    registration: MyEntry
    organises: bool
    now: datetime
    tasks: list[TaskEntry]
    standing: list[Leaderboard]

    @field_validator("standing", mode="before")
    @classmethod
    def _standing(cls, found: Any) -> Any:
        return [
            leaderboard_of(each) if isinstance(each, leaderboards.LeaderboardView) else each
            for each in found
        ]


class Rate(BaseModel):
    """At most `count` submissions in any `per` seconds."""

    count: int
    per: int


class Submissions(BaseModel):
    """What a submit is counted against: at most `max` submissions in all,
    and at most `rate` of them in any window.
    """

    max: int
    rate: Rate


InputType = Literal["text", "number", "boolean", "enum", "file", "folder"]
"""The types a contestant input has."""


class InputPart(BaseModel):
    """One part of an input given in parts."""

    title: str | None = None
    max_size: int

    @model_validator(mode="before")
    @classmethod
    def _of(cls, given: Any) -> Any:
        if dataclasses.is_dataclass(given) and not isinstance(given, type):
            return {each.name: getattr(given, each.name) for each in dataclasses.fields(given)}
        return given


class InputField(BaseModel):
    """One input the contestant gives, with what its form shows: its
    `label`, the task's, else its key, and `max_size`, the most its files
    may total in bytes. A number input's default is served as its exact
    digits, as its bounds are.
    """

    id: str
    type: InputType
    label: str
    options: list[Option] | None
    default: Value | None
    min: Exact | None
    max: Exact | None
    max_size: int
    parts: list[InputPart] | None = None

    @model_validator(mode="before")
    @classmethod
    def _exact_default(cls, given: Any) -> Any:
        # A route answers the services' own `Field`, read by its attributes; a test
        # or a client gives a dict.
        if dataclasses.is_dataclass(given) and not isinstance(given, type):
            given = {each.name: getattr(given, each.name) for each in dataclasses.fields(given)}
        found = given if isinstance(given, dict) else None
        if found is None or found.get("type") != "number":
            return given
        default = found.get("default")
        if isinstance(default, int | float | Decimal) and not isinstance(default, bool):
            return {**found, "default": exactly(default)}
        return given


class TaskRun(BaseModel):
    """A run whose inputs the task's `show` shows now, before any
    submission: its place in its group from 1, and its `key`, the inputs of
    its test the entry names, a number or text as it is and a file or folder
    as `{"file": <path>}` or `{"folder": <path>}`.
    """

    group: str
    place: int
    key: dict[str, Any]


class TaskPage(BaseModel):
    """A task as the caller reads it, with its statement in Markdown.
    `marks`, how many of their contestant's submissions they may mark, is null
    unless the contest's entry for the task gives `marks` or a leaderboard
    reads which of the task's submissions a contestant marks, and their
    contestant is approved. `shown_inputs` are the task's settings its `show`
    shows now, by name, a number or text as it is and a file or folder as
    `{"file": <path>}` or `{"folder": <path>}`, each fetched by its own
    route.
    """

    name: str
    label: str
    title: str
    statement: str
    submissions: Submissions
    inputs: list[InputField]
    release: TaskRelease
    due: datetime | None
    closes: datetime | None
    marks: int | None
    runs: list[TaskRun] = []
    shown_inputs: dict[str, Any] = {}


class ShownFile(BaseModel):
    """One file of an input `show` shows: its path below the folder, null
    for an input that is a file.
    """

    path: str | None
    download: str


class ShownInputFiles(BaseModel):
    """The files of an input `show` shows that is a file or a folder: the
    file itself, or each file in the folder, in order.
    """

    files: list[ShownFile]

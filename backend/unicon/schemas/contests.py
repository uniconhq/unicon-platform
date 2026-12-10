"""What the contest and task routes take and answer with. A task's timeline
goes out as the forge's own `Timeline` says it, its numbers exactly.
"""

from datetime import datetime
from typing import Literal

from forge.api.contest_home import State
from forge.api.tasks import PlaceMay, TakeOut
from pydantic import BaseModel, ConfigDict, Field

from unicon.schemas.publications import DefinitionError, Publication


class Named(BaseModel):
    """An org, a contest or a task, by the name people call it."""

    name: str


class ListedTask(BaseModel):
    """A task in its contest's list, by name, and whether the caller manages it."""

    name: str
    may_manage: bool


class ListedContest(BaseModel):
    """A contest in its org's list or read alone, by name, with its state,
    start and end as its settings say them, all three null when its
    settings cannot be read. `may` is what the caller may do there, told
    even then.
    """

    name: str
    state: State | None
    start: datetime | None
    end: datetime | None
    may: PlaceMay


class CreateContest(BaseModel):
    """A contest to make, titled `title` or, without one, its name."""

    name: str
    title: str | None = None


class CreateTask(BaseModel):
    """A task to make, titled `title` or, without one, its name."""

    name: str
    title: str | None = None


class ResultsAction(BaseModel):
    """One staff action on a task's results: `released` or `hidden_again`,
    by whom, by user id and `by_name`, their username, null when the forge
    does not say, and when.
    """

    action: Literal["released", "hidden_again"]
    by: int
    by_name: str | None
    at: datetime


class Results(BaseModel):
    """Where a task's results stand: whether they are released now, showing
    every entrant what the task's `show` lists under `after_release`, and every
    release and take-back, oldest first.
    """

    released: bool
    history: list[ResultsAction]


class ResultsRequest(BaseModel):
    """A release of a task's results or a take-back. Without `confirm`
    nothing changes, and the answer is `confirmation_required` with the
    words to show.
    """

    confirm: bool = False


class Toolchain(BaseModel):
    """A language's toolchain as people say it: the language's `name`,
    the `tool` picked with its version, and the `version` the task named,
    none for the newest.
    """

    model_config = ConfigDict(from_attributes=True)

    name: str
    tool: str
    version: str | None


class Pictures(BaseModel):
    """What a statement's picture may be: at most `most` bytes, and a file
    ending in one of `endings`, in lower case without the dot.
    """

    most: int
    endings: list[str]


class TaskState(BaseModel):
    """Where a task's files stand: the version at their head, the latest
    publication or none, and whether the head is a draft, a state no
    publication froze. A draft carries the errors that keep it from
    publishing; a draft with none was held back, or has not been saved since
    it was made. `statement_written` says whether the latest publication
    holds a statement, there, not blank and not the starter's placeholder,
    false when nothing is published, and `head_statement_written` the same
    of the head. `results` says where the task's results stand, and `may`
    what the caller may do at the task.
    """

    head: str
    latest: Publication | None
    draft: bool
    errors: list[DefinitionError]
    statement_written: bool
    head_statement_written: bool
    results: Results
    may: PlaceMay
    toolchains: dict[str, Toolchain] = Field(default_factory=dict)


class TaskDetail(TaskState):
    """A task's state as its own page reads it, with `pictures`, what a
    picture added to its statement may be."""

    pictures: Pictures


class Timeline(BaseModel):
    """A task's timeline in its contest, from its entry in `contest.yaml`,
    each at its default where the entry gives none: `release_at`, the
    contest's start unless the entry says; `due`, after which a submission
    is late, none unless the entry says; and `closes`, the contest's end
    unless the entry says.
    """

    release_at: datetime
    due: datetime | None
    closes: datetime


class TaskStanding(BaseModel):
    """One task of a contest as its organisers work from it: the task by
    name, its letter by its place in the contest's `tasks`, where its files
    stand as `GET <task>` gives it, and its timeline from its entry, each
    time at its default where the entry gives none: `release_at`, `due`,
    null on a task with no due, and `closes`.

    `withdrawn` says the task is withdrawn from the contest: it keeps its
    place and its letter, entrants do not see it and no leaderboard counts
    it, until it is put back. `submissions` is how many submissions it has,
    any entrant's, and `take_out` what taking it out of the contest would
    do, for the dialog that asks first: `remove`, while it has none, which
    deletes it, or `withdraw`, once it has; null while it is withdrawn,
    when it can only be put back.
    """

    task: Named
    label: str
    state: TaskState
    timeline: Timeline
    withdrawn: bool
    submissions: int
    take_out: TakeOut | None


class TakeOutRequest(BaseModel):
    """What taking a task out of its contest should do, as the organiser
    confirmed it: `remove` or `withdraw`, as the task list's `take_out`
    said when the dialog asked.
    """

    confirmed: TakeOut


class TakenOut(BaseModel):
    """What taking the task out did: `remove`d it or `withdraw`n it."""

    done: TakeOut


class PutBack(BaseModel):
    """A withdrawn task put back: what each leaderboard reports of its tasks now,
    as a save of the contest's settings answers.
    """

    notes: list[str]

"""What the contest and task routes take and answer with. A task's timeline
goes out as the domain's `Timeline` says it, its numbers exactly.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from unicon.domain.definitions import State
from unicon.http.schemas.publications import DefinitionError, Publication
from unicon.services.may import PlaceMay
from unicon.services.tasks import Missing
from unicon.services.tasks.withdrawing import TakeOut


class Named(BaseModel):
    """An org, a contest or a task, by the name people call it."""

    name: str


class ListedTask(BaseModel):
    """A task in its contest's list, by name, and whether the caller manages it."""

    name: str
    may_manage: bool


class ListedContest(BaseModel):
    """A contest in its org's list or read alone: its state, start and end
    are all three null when its settings cannot be read. `may` is what the
    caller may do there, told even then.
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
    """One manager's action on a task's results. `by_name` is null when
    Forgejo does not say.
    """

    action: Literal["released", "hidden_again"]
    by: int
    by_name: str | None
    at: datetime


class Results(BaseModel):
    """Where a task's results stand: whether they are released now, showing
    every contestant what the task's `show` lists under `after_release`, and
    every release and take-back, oldest first.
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
    """Where a task's files stand. A draft is a head no publication froze; it
    carries the errors that keep it from publishing, and a draft with none
    was held back, or has not been saved since it was made.
    `statement_written` says whether the latest publication holds a
    statement, not blank and not the starter's placeholder, and
    `head_statement_written` the same of the head. `missing` is what the
    task still needs before it is ready: its statement, `statement`, then
    each part of `task.yaml` its save is refused at, by its top key, with the
    first problem there, the parts in the save's order.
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
    missing: list[Missing]


class TaskDetail(TaskState):
    """A task's state as its own page reads it, with `pictures`, what a
    picture added to its statement may be."""

    pictures: Pictures


class Timeline(BaseModel):
    """A task's timeline in its contest, from its entry in `contest.yaml`,
    each at its default where the entry gives none: `release_at`, the
    contest's start; `due`, after which a submission is late, none; and
    `closes`, the contest's end.
    """

    release_at: datetime
    due: datetime | None
    closes: datetime


class TaskStanding(BaseModel):
    """One task of a contest as its organisers work from it.

    A `withdrawn` task keeps its place and its letter, contestants do not see it
    and no leaderboard counts it, until it is put back. `take_out` is what
    taking it out of the contest would do, for the dialog that asks first:
    `remove`, while it has no submissions, which deletes it, or `withdraw`,
    once it has; null while it is withdrawn, when it can only be put back.
    `marks` is how many of its submissions a contestant may mark, null while
    no leaderboard reads the ones marked.
    """

    task: Named
    label: str
    state: TaskState
    timeline: Timeline
    withdrawn: bool
    submissions: int
    take_out: TakeOut | None
    marks: int | None


class UnlistedTask(BaseModel):
    """A task of the contest that its settings do not list. Taking it out
    removes it while it has no `submissions`; one that has some can only be
    listed in the settings again.
    """

    task: Named
    submissions: int


class TakeOutRequest(BaseModel):
    """What taking a task out of its contest should do, as the task list's
    `take_out` said when the dialog asked.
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

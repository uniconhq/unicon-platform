"""What the save takes and answers with, and a task's publications, a
refused one with the checks that refused it. A save comes back as one of
two outcomes: published, with the new publication, or a draft, with the
version written and either the errors that kept it from publishing, each
at its YAML path, or what it held back while the contest runs.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from forge.api.publications import TaskRequest as ForgeTaskRequest
from forge.api.types import RunState, Uploaded
from pydantic import BaseModel, BeforeValidator, model_validator

from unicon.schemas.exact import Exact, Values
from unicon.schemas.files import Encoding, written_content
from unicon.schemas.submissions import Outcome


class DefinitionError(BaseModel):
    """One thing wrong with a definition file: where, as its keys and list
    indices, such as `["tasks", 1, "due"]`, empty for the file as a whole
    and one file path for a file, and a sentence a form shows there.
    """

    path: list[str | int]
    message: str


def _number_of(publication: Any) -> Any:
    """A publication's number among its task's, from the forge's id for it,
    which is built from the keys the task is filed under and stays home.
    """
    if isinstance(publication, str) and "#" in publication:
        return int(publication.rsplit("#", 1)[1])
    return publication


PublicationNumber = Annotated[int, BeforeValidator(_number_of)]
"""A publication by its number among its task's publications."""

Check = Literal["checking", "refused", "replaced", "unchecked"]
"""Where a publication stands while its save is checked:
`checking`, its pipeline queued or running, or ended by the system and
to be tried again; `refused`, it did not pass, so entrants keep being
graded on the publication before it; `unchecked`, it was made and its
save failed before a row checked it; or `replaced`, a later save took
its place before it ended. Null once it passed, or on a task that is
not checked.
"""


class CheckRun(BaseModel):
    """One run of a check as its save graded it: its `id`, its `key` as
    the plan gives it, its `state`, null for a run its steps graded, the
    numbers its steps reported, exactly, and the outcomes, each a word
    with its colour."""

    id: str
    key: dict[str, Any]
    state: RunState | None
    reports: dict[str, Exact]
    outcomes: dict[str, Outcome]


class FailedCheck(BaseModel):
    """A check that refused its save, for the task's organisers: its
    `index` in `checks`, from 1; why it failed, a sentence each, at most
    20; its `runs`; the outcome of each of its steps done once, and of
    each step done per run the outcome it gives once for all its runs
    (`compile_error`, else `finished`), by step (`steps`); the number each
    value's program reported, exactly, or its text, by value; and the fault
    of its steps, null when none. Entrants never read a check."""

    index: int
    failing: list[str]
    runs: list[CheckRun]
    steps: dict[str, str]
    values: dict[str, Exact | str]
    error: str | None


class Publication(BaseModel):
    """One publication: its number among the task's publications, the version
    it froze, whether it changed how the task grades and what, and when.
    Which workflow each of its
    workflow names was at the forge stays out. `check` is where its save's
    check stands, null once it passed or on a task that is not checked;
    once it is `refused`, `failed_checks` lists each of the task's checks
    that did not get what it expects, or `failed_packages` the log of each
    build of its packages that failed, which names the package; both empty
    otherwise.
    """

    number: int
    version: str
    grading_changed: bool
    changes: list[str]
    at: datetime
    check: Check | None = None
    failed_checks: list[FailedCheck] = []
    failed_packages: list[str] = []


class FileChange(BaseModel):
    """One file of a save, with the token it was read with: typed as
    `content`, uploaded for this path as `upload`, or removed with `remove:
    true`, exactly one of the three. The token is null for a file the save
    creates, and a removal always carries one. Removing a folder, such as a
    test, is removing each file under it, named one by one.
    """

    path: str
    token: str | None
    encoding: Encoding = "utf-8"
    content: str | None = None
    upload: uuid.UUID | None = None
    remove: bool = False

    @model_validator(mode="after")
    def _written_or_removed(self) -> Self:
        if self.remove:
            if self.content is not None or self.upload is not None:
                raise ValueError("A file being removed cannot also have content or an upload.")
            if self.token is None:
                raise ValueError("To remove a file, say which version of it was read.")
        self.edit_content()
        return self

    def edit_content(self) -> bytes | Uploaded | None:
        """What the save writes at the path, or none to remove the file."""
        if self.remove:
            return None
        return written_content(self.encoding, self.content, self.upload)


class TaskRequest(BaseModel):
    """The task request at the head, which forge builds the task's
    Forgejo files and `task.yaml` from, with the token a save carries back
    and the version it was read at."""

    request: Values
    token: str
    version: str

    @classmethod
    def of(cls, found: ForgeTaskRequest) -> Self:
        return cls(request=found.request, token=found.token, version=found.version)


class RequestChange(BaseModel):
    """The whole task request a save writes, with the token it was read with."""

    request: Values
    token: str


class SaveRequest(BaseModel):
    """The files a save writes, several at once, and the task `request`
    when it changes. `keep_as_draft` writes them
    as a draft that says what it held back and publishes nothing, on any
    save. Otherwise, while the task's contest runs, `confirm` publishes a
    save, which every save that would publish something new needs then; an
    empty save with `confirm` publishes a draft kept earlier. `asked` is the
    `confirmation_required`'s own: with it, the confirmation stands only
    while the head and the latest publication are the ones asked about.
    """

    changes: list[FileChange] = []
    request: RequestChange | None = None
    confirm: bool = False
    asked: str | None = None
    keep_as_draft: bool = False
    message: str | None = None

    @model_validator(mode="after")
    def _one_change_per_path(self) -> Self:
        paths = [change.path for change in self.changes]
        if len(set(paths)) != len(paths):
            raise ValueError("Each file can appear only once in a save.")
        return self


class RestoreRequest(BaseModel):
    """Save the task as it was at `version`, a version a publication or a
    draft was saved at, with `confirm`, `asked` and `keep_as_draft` doing
    what they do for a save.
    """

    version: str
    confirm: bool = False
    asked: str | None = None
    keep_as_draft: bool = False


class SaveEffect(BaseModel):
    """What a save does, in the words and parts a running contest's
    `confirmation_required` asks with: `summary`, "Results change." or
    "Nobody's result changes.", with `results_change` its flag; and the
    sentences under "Runs again", "Scores" and "What entrants read", each
    list holding at least one, a "nothing changes" line when nothing does.
    """

    results_change: bool
    summary: str
    runs_again: list[str]
    scores: list[str]
    reading: list[str]


class Published(BaseModel):
    """A save that published: the new publication's number among the task's,
    whether it changed how the task grades, and what, the notes the save
    makes of the task beside publishing it, how many submissions it
    `regraded`, queued to be graded again against it, and `rescored`,
    scored again without grading, and what it did,
    `effect`, in the words the question before a save in a running contest
    uses. `check` is `checking` while the new publication is checked before
    it takes over, as is a save of the same files that checks a refused one
    again. `regrade` is the regrade the save started, whose summary the
    task's regrades read, null when it started none now: a task checked
    first starts its regrade once the check passes.
    """

    number: int
    grading_changed: bool
    changes: list[str]
    notes: list[str]
    regraded: int
    rescored: int
    effect: SaveEffect
    check: Check | None = None
    regrade: uuid.UUID | None = None


class Draft(BaseModel):
    """A save kept as a draft: the version its files were written as, the
    errors that kept it from publishing, and what it held back.
    """

    version: str
    errors: list[DefinitionError]
    held_back: list[str]


class Preparing(BaseModel):
    preparation: uuid.UUID
    version: str
    status: Literal["preparing"] = "preparing"


class Preparation(BaseModel):
    id: uuid.UUID
    status: Literal["preparing", "ready", "refused", "replaced"]
    reason: str | None
    deadline_at: datetime
    result: Published | None


SaveResult = Published | Draft | Preparing
"""A save's answer: published, or kept as a draft."""

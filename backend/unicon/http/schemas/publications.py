"""What the save takes and answers with, and a task's publications, a
refused one with the checks that refused it.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, BeforeValidator, model_validator

from unicon.domain.content import Uploaded
from unicon.domain.step_data import RunState
from unicon.http.schemas.exact import Exact, Values
from unicon.http.schemas.files import Encoding, written_content
from unicon.http.schemas.formulas import Formula
from unicon.http.schemas.submissions import Outcome
from unicon.services.publications.task_files import TaskRequest as DomainTaskRequest


class DefinitionError(BaseModel):
    """One thing wrong with a definition file: where, as its keys and list
    indices, such as `["tasks", 1, "due"]`, empty for the file as a whole
    and one file path for a file.
    """

    path: list[str | int]
    message: str


def _number_of(publication: Any) -> Any:
    """A publication's number among its task's, from Forgejo's id for it,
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
to be tried again; `refused`, it did not pass, so contestants keep being
graded on the publication before it; `unchecked`, it was made and its
save failed before a row checked it; or `replaced`, a later save took
its place before it ended. Null once it passed, or on a task that is
not checked.
"""


class CheckRun(BaseModel):
    """One run of a check as its save graded it: its `state` is null for a
    run its steps graded."""

    id: str
    key: dict[str, Any]
    state: RunState | None
    reports: dict[str, Exact]
    outcomes: dict[str, Outcome]


class FailedCheck(BaseModel):
    """A check that refused its save, for the task's organisers: its
    `index` in `checks`, from 1; why it failed, a sentence each, at most
    20; and by step (`steps`), the outcome of each step done once, and of
    each step done per run the outcome it gives once for all its runs
    (`compile_error`, else `finished`). Contestants never read a check."""

    index: int
    failing: list[str]
    runs: list[CheckRun]
    steps: dict[str, str]
    values: dict[str, Exact | str]
    error: str | None


class FailedProgram(BaseModel):
    """A program of the task's or its workflow's that does not compile, which
    refused its save: the step or the value it is for (`name`), the files
    and folders it is compiled from, and what the compiler printed, empty
    when it printed nothing."""

    name: str
    files: list[str]
    log: str


class Publication(BaseModel):
    """One publication. Which workflow each of its workflow names was at
    Forgejo stays out. Once `check` is `refused`, `failed_checks` lists each
    of the task's checks that did not get what it expects, and
    `failed_programs` each program that does not compile, both empty
    otherwise.
    """

    number: int
    version: str
    grading_changed: bool
    changes: list[str]
    at: datetime
    check: Check | None = None
    failed_checks: list[FailedCheck] = []
    failed_programs: list[FailedProgram] = []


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
    """The task request at the head, which Unicon builds the task's
    Forgejo files and `task.yaml` from."""

    request: Values
    token: str
    version: str
    formulas: dict[str, Formula]

    @classmethod
    def of(cls, found: DomainTaskRequest) -> Self:
        return cls(
            request=found.request,
            token=found.token,
            version=found.version,
            formulas={name: Formula.of(each) for name, each in found.formulas.items()},
        )


class RequestChange(BaseModel):
    """The whole task request a save writes, with the token it was read with."""

    request: Values
    token: str


class SaveRequest(BaseModel):
    """The files a save writes, and the task `request` when it changes.
    `keep_as_draft` writes them as a draft and publishes nothing, on any
    save. Otherwise, while the task's contest runs, every save that would
    publish something new needs `confirm`; an empty save with `confirm`
    publishes a draft kept earlier. `asked` is the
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
    `confirmation_required` asks with. Each list holds at least one
    sentence, a "nothing changes" line when nothing does.
    """

    results_change: bool
    summary: str
    runs_again: list[str]
    scores: list[str]
    reading: list[str]


class Published(BaseModel):
    """A save that published: how many submissions it `regraded`, queued to
    be graded again against it, and `rescored`, scored again without
    grading. `check` is `checking` while the new publication is checked
    before it takes over, as is a save of the same files that checks a
    refused one again. `regrade` is null when it started none now: a task
    checked first starts its regrade once the check passes.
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
    """A save kept as a draft."""

    version: str
    errors: list[DefinitionError]
    held_back: list[str]


class Preparing(BaseModel):
    preparation: uuid.UUID
    version: str
    status: Literal["preparing"] = "preparing"


class Preparation(BaseModel):
    """`errors` are the problems behind `reason` that have a place in the
    task, such as a package that cannot be installed; empty otherwise.
    """

    id: uuid.UUID
    status: Literal["preparing", "ready", "refused"]
    reason: str | None
    errors: list[DefinitionError]
    result: Published | None


SaveResult = Published | Draft | Preparing
"""A save's answer: published, or kept as a draft."""

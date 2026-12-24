"""What the grading routes take and answer with. Who submitted and a
contest's queue depth go out as the services' own `Submitter` and
`QueueDepth`.
"""

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from unicon.domain.grading import GradingStatus
from unicon.domain.regrades import ChangeKind, RegradeCause
from unicon.http.schemas.contestants import ContestantRef
from unicon.http.schemas.exact import Exact
from unicon.http.schemas.leaderboards import Counted, Header, SortKey
from unicon.http.schemas.publications import PublicationNumber
from unicon.http.schemas.submissions import Outcome
from unicon.services.grading import GradingMay, Submitter

USERNAME_PATTERN = r"^[A-Za-z0-9](?:[-._]?[A-Za-z0-9])*$"
"""Letters, digits, `-`, `_` and `.`, beginning and ending with a letter or
a digit, no two of `-`, `_` and `.` side by side: Forgejo's rule."""
USERNAME_MAX = 40


class CancelRequest(BaseModel):
    """Why a manager ends the submission, a sentence its contestant reads."""

    reason: str


class EnterMarkRequest(BaseModel):
    """A mark for one of a submission's values that reads an `entered`
    block, written out as a plain decimal, such as `7.5`, as text so it
    stays exact. Null or "" clears the mark. `seen` is the mark the caller was
    shown, as the queue gives it, null for none: when it has changed since,
    nothing is written.
    """

    value: str = Field(max_length=64)
    seen: str | None
    mark: str | None = Field(default=None, max_length=40)


class EnteredMark(BaseModel):
    """A mark as it was kept, null when it was cleared. Every mark entered
    is kept, a clear included, and the latest is the value's.
    """

    value: str
    mark: str | None
    by: int
    at: datetime


class CountedBy(BaseModel):
    """A leaderboard's cell that counted a submission."""

    leaderboard: str
    column: str


class QueuedMark(BaseModel):
    """One of the task's `entered` values and the submission's mark for it,
    null while none is entered, with the least and the most it may be."""

    value: str
    mark: Exact | None
    at_least: Exact
    at_most: Exact


class QueuedSubmission(BaseModel):
    """A submission a contestant's cells counted, with each of the task's `entered`
    values and its mark, in the task's order.
    """

    number: int
    counted_by: list[CountedBy]
    marks: list[QueuedMark]


class QueuedContestant(BaseModel):
    """A contestant in a task's grading queue: when the task closed for them, their
    extension included, and the submissions their cells counted, oldest first.
    """

    contestant: ContestantRef
    closed_at: datetime
    submissions: list[QueuedSubmission]


class RegradeChange(BaseModel):
    """What a regrade did to one submission: the attempt whose result it
    replaced, `earlier`, the one that counted when the regrade began, null
    when there was none, beside its own attempt, `now`, null while it has no
    result.

    `regraded`, graded with an earlier result; `new`, graded with no earlier
    result; `running`, still being graded; `failed`, no result yet, its
    latest attempt a system error or cancelled; `over_limit`, not graded,
    its contestant at the task's most submissions.
    """

    change: ChangeKind
    earlier: int | None
    now: int | None


class RegradeCounts(BaseModel):
    """How many of a regrade's submissions each change counts."""

    regraded: int
    new: int
    running: int
    failed: int
    over_limit: int


class RegradeSummary(BaseModel):
    """A task's latest regrade of many as the contest's page shows it, "Regrade
    of A: 120 graded": `label`, the letter of its place in the contest's
    `tasks`, null once the contest no longer lists it; `cause`, a manager's
    `rejudge` or the `save` that published `publication`;
    `started_by_name`, null when Forgejo does not say; and how many it
    `graded`, finishing with a result (`regraded` and `new` together). It
    stays until a newer regrade of the task replaces it or a manager of the
    task dismisses it.
    """

    id: uuid.UUID
    task: str | None
    label: str | None
    cause: RegradeCause
    publication: PublicationNumber
    started_at: datetime
    started_by: int | None
    started_by_name: str | None
    total: int
    graded: int
    running: bool
    counts: RegradeCounts
    may_manage: bool

    @field_validator("counts", mode="before")
    @classmethod
    def _by_name(cls, given: Any) -> Any:
        if isinstance(given, Mapping):
            return {str(change): count for change, count in given.items()}
        return given


class ValueChange(BaseModel):
    """One value of a submission a regrade changed: its number `before` and
    `after` are null where it had none, waits or is text. A value has no
    direction: up and down are a row's place on a leaderboard."""

    name: str
    before: Exact | None
    after: Exact | None
    waiting: bool
    text_before: str | None = None
    text_after: str | None = None
    outcome_before: Outcome | None = None
    outcome_after: Outcome | None = None


class SubmissionChange(BaseModel):
    """One submission a regrade changed: `grading` is its latest attempt of
    the regrade, and `contestant` whose it is, since numbers are each contestant's own."""

    grading: uuid.UUID
    contestant: ContestantRef
    number: int
    values: list[ValueChange]


class CellDiff(BaseModel):
    """One displayed cell of a row before the regrade and after, and the
    submissions the cell after leaves out as still waiting, as the
    leaderboard does."""

    column: str
    before: Exact | None
    after: Exact | None
    waiting: list[Counted]
    text_before: str | None = None
    text_after: str | None = None
    outcome_before: Outcome | None = None
    outcome_after: Outcome | None = None


class RowDiff(BaseModel):
    """One row of a leaderboard before the regrade and after: its place on
    each side, null on a leaderboard with no `sort` or, before, for a row
    that had none, and its submissions of the task the regrade is still
    grading, whose earlier result the after side reads until it ends."""

    contestant: ContestantRef
    place_before: int | None
    place_after: int | None
    cells: list[CellDiff]
    regrading: list[Counted]


class LeaderboardDiff(BaseModel):
    """One leaderboard that reads the regraded task, directly or through another
    leaderboard's column, as organisers read it, every row and cell and no freeze;
    `unread` with no rows when the publication the results counted under
    before no longer reads, so there is nothing to compare."""

    leaderboard: str
    title: str
    headers: list[Header]
    sort: list[SortKey]
    rows: list[RowDiff]
    unread: bool


class RunRegradeSummary(BaseModel):
    """A regrade by what it changed: how many it cannot compare, `unread`,
    since the publication their result counted under no longer reads;
    `changed`, each submission whose values it changed, in the order they
    were made, at most 100, with `more_changed` counting the rest, an
    attempt compared with the one that counted when the regrade began, the
    extensions and marks as they stand now; and `leaderboards`, given to a
    manager or admin of the contest alone, null for anyone else.
    """

    id: uuid.UUID
    cause: RegradeCause
    publication: PublicationNumber
    total: int
    running: int
    failed: int
    unread: int
    changed: list[SubmissionChange]
    more_changed: int
    leaderboards: list[LeaderboardDiff] | None


class Grading(BaseModel):
    """One grading as an organiser managing its task reads it: `latest`, the
    attempt a manager cancels or retries; `submitted_by`, the member who sent the
    submission; and `automatic`, the platform made it by itself, retrying
    the attempt before it once that failed.

    On a latest attempt that has not finished with a result, still being
    graded, a system error or a manager cancelled, `last_good` is the latest
    earlier attempt that did, the one its submission counts meanwhile on
    the leaderboards and to its contestant; null on any other, and when no
    attempt has a result.

    An attempt that is `over_limit` was made to grade a delayed submission
    again and ended at once, run by nothing, since its contestant had no room
    left under the task's most submissions: `limit` is that most, null on
    every other status. On a latest attempt of a submission with no result
    that reads as `system_error` or `over_limit`, `retry_limit` is the
    task's most when a retry now would end over the limit, so the retry's
    confirmation says so before it runs ("Not graded: the contestant has
    reached the limit of 10 submissions for this task."); null otherwise,
    when a retry would grade it. `regrade` is the regrade of many the
    attempt belongs to, null for none; `change`, given only on the feed read
    by `regrade`, what that regrade did to the submission. `scored` says
    whether the grading has scoring, so a manager may score it again.
    """

    id: uuid.UUID
    submission_number: int
    submitted_at: datetime
    publication: PublicationNumber
    attempt: int
    latest: bool
    submitted_by: int
    status: GradingStatus
    error: str | None
    cancel_reason: str | None
    queued_at: datetime
    dispatched_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    automatic: bool
    last_good: int | None
    limit: int | None
    retry_limit: int | None
    regrade: uuid.UUID | None
    change: RegradeChange | None
    scored: bool


class FeedEntry(BaseModel):
    """One grading among a task's or a contest's: `task` is null for a task
    the platform has no name for, and `label` null once the contest no
    longer lists it or its settings do not read. In `by`, `username` is
    null when Forgejo did not say. `may` says whether the caller may
    retry the grading, score it again and cancel it: null for each they
    may, and otherwise the sentence the action would be refused with.
    """

    grading: Grading
    task: str | None
    label: str | None
    by: Submitter
    may_manage: bool
    may: GradingMay


class Rejudged(BaseModel):
    """What a rejudge did: `cancelled`, the unfinished attempts against an
    older publication it cancelled first; `left_running`, those it left to
    finish against the current one; and `regrade`, null when it made no
    attempt.
    """

    publication: PublicationNumber
    queued: int
    cancelled: int
    left_running: int
    over_limit: int
    regrade: uuid.UUID | None

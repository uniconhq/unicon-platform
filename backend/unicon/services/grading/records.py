import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from unicon.domain.grading import GradingStatus
from unicon.domain.ids import PublicationId, TaskId, WorkspaceId
from unicon.domain.regrades import Compared

NO_SUCH_GRADING = "There is no such grading."
NO_SUCH_SUBMISSION = "There is no such submission."
LIST_LIMIT = 500

REFUSED = "The grading service refused the platform."
NO_RUN = "The grading service answered without starting the grading."
NO_ANSWER = "The grading service did not answer."
NO_ANSWER_IN_A_DAY = "The grading service did not answer for a day."
UNREAD_OUTPUTS = "What the grading's pipeline left does not read."
UNREAD_PIPELINE = "The grading service refused to give the grading's pipeline."
PUBLICATION_GONE = "The publication it grades against is gone."


@dataclass(frozen=True, slots=True)
class GradingRecord:
    """One grading as an organiser reads it. `error` on one still queued says
    why its pipeline is not started yet.

    `last_good`, on a latest attempt without a result, is the earlier one its
    submission counts meanwhile. `retry_limit` is set when a retry now would
    end over the limit, so the retry's confirmation can say so before it
    runs. `change` is given only where the gradings are read by regrade.
    """

    id: uuid.UUID
    task: TaskId
    workspace: WorkspaceId
    submission_number: int
    submitted_at: datetime
    publication: PublicationId
    attempt: int
    latest: bool
    submitted_by: int
    status: GradingStatus
    error: str | None
    result: dict[str, Any] | None
    queued_at: datetime
    dispatched_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    cancel_reason: str | None = None
    automatic: bool = False
    last_good: int | None = None
    limit: int | None = None
    retry_limit: int | None = None
    regrade: uuid.UUID | None = None
    change: Compared | None = None
    scored: bool = False


@dataclass(frozen=True, slots=True)
class Submitter:
    """Whose a submission is, and the member who sent it. The username is
    none when Forgejo does not say."""

    contestant: uuid.UUID
    contestant_name: str | None
    user_id: int
    username: str | None


@dataclass(frozen=True, slots=True)
class GradingMay:
    """None for each action the reader may take, else the sentence it would
    refuse with."""

    retry: str | None
    score_again: str | None
    cancel: str | None


@dataclass(frozen=True, slots=True)
class FeedEntry:
    """One grading among a task's or a contest's. The label is the letter
    of the task's place in the contest's `tasks`, none once the contest no
    longer lists it or its settings do not read.
    """

    grading: GradingRecord
    by: Submitter
    task_name: str | None
    label: str | None
    may_manage: bool
    may: GradingMay


@dataclass(frozen=True, slots=True)
class QueueDepth:
    """`dispatched` gradings are held by the CI until a machine takes them;
    `failed` counts latest attempts that read as a system error, and `total`
    every grading there is, done or not.
    """

    queued: int
    dispatched: int
    failed: int
    total: int


@dataclass(frozen=True, slots=True)
class Rejudged:
    """What a rejudge did; `regrade` is none when it made no attempt."""

    task: TaskId
    publication: PublicationId
    queued: int
    cancelled: int
    left_running: int
    over_limit: int = 0
    rescored: int = 0
    regrade: uuid.UUID | None = None

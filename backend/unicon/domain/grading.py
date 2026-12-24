"""Grading as the services and the port describe it: where one grading
stands, the pipeline Forgejo runs for it, what that pipeline reads as, and
the clocks a grading keeps to.

A grading that ends in `system_error` is tried again once by itself, so a
second failure waits for a manager. Of a submission's attempts, the latest that
finished with a result counts: a failure or a cancel never takes a result away.
"""

import math
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from unicon.domain import exact_json
from unicon.domain.errors import InvalidReason
from unicon.domain.ids import OrgId, PipelineId, PublicationId, SubmissionId, TaskId, VersionId
from unicon.domain.machines import LABEL_NAME

CHECKOUT_ALLOWANCE = timedelta(minutes=4)
"""What a step's job is allowed for its checkout, on top of its wall time."""
WALL_CEILING = timedelta(minutes=25)
BASE_WALL = timedelta(seconds=60)
STEP_OVERHEAD = timedelta(seconds=15)
START_WAIT = timedelta(minutes=1)
"""How long a grading stays queued before the sweep starts it itself."""
QUEUED_LIMIT = timedelta(hours=24)
"""How long after its first start that Forgejo did not answer a grading ends
as a system error, for a manager to retry."""
NEVER_BEGAN = "The grading's pipeline never began on a machine."
GONE = "The grading's pipeline is gone from the grading service."

GRADE_FILE = "grade.yml"
SAVE_FILE = "save.yml"
SCORE_FILE = "score.yml"
WORKFLOW_FILES = {"grading": GRADE_FILE, "save": SAVE_FILE, "score": SCORE_FILE}
"""The file a grading's pipeline runs, by the row's `pipeline`."""


@dataclass(frozen=True, slots=True)
class Dispatch:
    """What one grading's pipeline is started for; `results` is the link a
    score row's `fetch` reads."""

    grading: uuid.UUID
    org: OrgId
    publication: PublicationId
    workflow: str
    submission: SubmissionId | None
    submission_version: VersionId | None
    results: str | None = None


@dataclass(frozen=True, slots=True)
class PipelineEnded:
    """What an event of Forgejo's says: a pipeline of the task ended. A hint
    to go and read it, never what it ended as."""

    task: TaskId
    pipeline: PipelineId


DONE_STATUSES = frozenset({"success", "failure", "cancelled", "skipped"})
"""The statuses of a pipeline whose every job is done (Forgejo's `DoneStatuses`)."""
BLOCKED = "blocked"
"""A pipeline's or a job's status while it waits on jobs before it."""


@dataclass(frozen=True, slots=True)
class PipelineState:
    """Where Forgejo has a pipeline: its status, when a machine first began
    it, none until then, and its jobs' statuses, read only for one that
    reads `blocked`."""

    status: str
    started: datetime | None
    jobs: tuple[str, ...] = ()

    def ended(self) -> bool:
        """Whether the pipeline is over: done, or stranded, a job failed
        and only blocked jobs left. Forgejo leaves a dead machine's later jobs
        blocked for a day, where a job failing on a machine skips them."""
        stranded = (
            "failure" in self.jobs
            and BLOCKED in self.jobs
            and all(job in DONE_STATUSES or job == BLOCKED for job in self.jobs)
        )
        return self.status in DONE_STATUSES or stranded


DISPATCH_INPUT_MAX = 64 * 1024
"""The most bytes Unicon sends as one dispatch input."""


@dataclass(frozen=True, slots=True)
class PipelineInput:
    """What a pipeline takes beside its files, as its `run` input. `runs` is
    its runs' ids in the task's order, which the files' per-run values line
    up with. Exec's image is by digest, so a machine pulls each release of
    exec itself."""

    runs: Sequence[str]
    runs_on: Sequence[str]
    minutes: Mapping[str, int]
    memory: Mapping[str, int]
    exec_image: str

    def text(
        self,
        grading: uuid.UUID,
        submission_repo: str,
        submission_commit: str,
        submission_token: str,
    ) -> str:
        """The `run` input; the submission's fields are empty for a save or a
        score. `line` names the files' concurrency group, so a second start
        of the same grading cancels the pipeline of the first.
        `ValueError` past `DISPATCH_INPUT_MAX`, or for a bad label."""
        for label in self.runs_on:
            if not LABEL_NAME.fullmatch(label):
                raise ValueError(f"{label!r} is not a label's name")
        found = exact_json.dumps(
            {
                "submission_repo": submission_repo,
                "submission_commit": submission_commit,
                "submission_token": submission_token,
                "runs_on": list(self.runs_on),
                "exec_image": self.exec_image,
                "minutes": dict(self.minutes),
                "memory": dict(self.memory),
                "runs": list(self.runs),
                "line": str(grading),
            }
        )
        if len(found.encode()) > DISPATCH_INPUT_MAX:
            raise ValueError(f"the run input is over {DISPATCH_INPUT_MAX} bytes")
        return found


@dataclass(frozen=True, slots=True)
class Artifact:
    id: int
    name: str
    size: int
    expired: bool = False


class GradingStatus(StrEnum):
    """Where one grading stands. `system_error` is a failure for a reason of
    the platform's, never a grade. `over_limit` was made to grade a delayed
    submission again and ended at once, since its contestant had no room left
    under the task's `submissions.max`.
    """

    QUEUED = "queued"
    DISPATCHED = "dispatched"
    RUNNING = "running"
    DONE = "done"
    CANCELLED = "cancelled"
    SYSTEM_ERROR = "system_error"
    OVER_LIMIT = "over_limit"


STATUS_WORDS = {
    GradingStatus.QUEUED: "is waiting to start",
    GradingStatus.DISPATCHED: "is starting",
    GradingStatus.RUNNING: "is being graded",
    GradingStatus.DONE: "has finished",
    GradingStatus.CANCELLED: "is already cancelled",
    GradingStatus.SYSTEM_ERROR: "failed with a system error",
    GradingStatus.OVER_LIMIT: "was over the submission limit",
}


UNFINISHED = (GradingStatus.QUEUED, GradingStatus.DISPATCHED, GradingStatus.RUNNING)
FINISHED = (
    GradingStatus.DONE,
    GradingStatus.CANCELLED,
    GradingStatus.SYSTEM_ERROR,
    GradingStatus.OVER_LIMIT,
)
WAITING = (GradingStatus.QUEUED, GradingStatus.DISPATCHED)
"""The statuses of a grading waiting for a machine to begin it, which a
contest's queue depth counts."""


CANCEL_REASON_MAX = 500
"""The longest sentence a manager cancels a grading with: a few lines its
contestant reads."""


def cancel_reason(reason: str) -> str:
    """The sentence a grading is cancelled with, trimmed."""
    trimmed = reason.strip()
    if not trimmed:
        raise InvalidReason("Give a reason, so the contestant knows why.")
    if len(trimmed) > CANCEL_REASON_MAX:
        raise InvalidReason(f"A reason can be at most {CANCEL_REASON_MAX} characters. Shorten it.")
    return trimmed


class Place(StrEnum):
    """Where one of a contestant's submissions to a task stands against the
    task's `submissions.max`. A `delayed` one, with no result and its latest
    attempt failed, holds no place while it waits.
    """

    HOLDS = "holds"
    DELAYED = "delayed"
    NONE = "none"


def room(places: Mapping[int, Place], limit: int, asking: Collection[int]) -> frozenset[int]:
    """Which of `asking`, a contestant's submissions by number, may be graded
    again under a `submissions.max` of `limit`. The places held count first;
    then the delayed and asked-for ones take what is left in the order they
    were made, so the earliest count: one delayed and not asked for keeps its
    place for its own retry.
    """
    asked = set(asking)
    holding = sum(
        1 for number, place in places.items() if place is Place.HOLDS and number not in asked
    )
    found: set[int] = set()
    for number in sorted(
        number for number, place in places.items() if number in asked or place is Place.DELAYED
    ):
        if holding >= limit:
            break
        holding += 1
        if number in asked:
            found.add(number)
    return frozenset(found)


def wall_of(time_ms: Collection[int]) -> int:
    """How long a run of containers with these time limits may take, in
    seconds, with a margin for each container and one for the run.
    """
    margin = BASE_WALL + STEP_OVERHEAD * len(time_ms)
    return max(1, math.ceil(sum(time_ms) / 1000 + margin.total_seconds()))

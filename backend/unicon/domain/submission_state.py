"""Where a submission stands as its contestant is told."""

from enum import StrEnum

from unicon.domain.grading import GradingStatus


class SubmissionState(StrEnum):
    """Where a submission stands as its contestant is told, in words that
    say nothing of the CI's stages. A run task's submission with no run
    shown during the contest is `submitted` once graded and until the task
    reveals, since `graded` would read as nothing run.
    """

    QUEUED = "queued"
    GRADING = "grading"
    GRADED = "graded"
    SUBMITTED = "submitted"
    DELAYED = "delayed"
    OVER_LIMIT = "over_limit"
    CANCELLED = "cancelled"


_TOLD = {
    GradingStatus.QUEUED: SubmissionState.QUEUED,
    GradingStatus.DISPATCHED: SubmissionState.GRADING,
    GradingStatus.RUNNING: SubmissionState.GRADING,
    GradingStatus.SYSTEM_ERROR: SubmissionState.DELAYED,
    GradingStatus.DONE: SubmissionState.GRADED,
    GradingStatus.CANCELLED: SubmissionState.CANCELLED,
    GradingStatus.OVER_LIMIT: SubmissionState.OVER_LIMIT,
}


def told(status: GradingStatus) -> SubmissionState:
    """A run in `system_error` is `delayed`, with nothing else of it,
    neither its cause nor what it reached: it is a fault of the platform's
    or of setter code and never of the contestant's, and the word tells no
    more of a sealed step than the wait it stands for does.
    """
    return _TOLD[status]

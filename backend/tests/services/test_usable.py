"""Which of a submission's attempts a leaderboard reads: the latest that
finished with a result, so a regrade, a system error or a manager's cancel never
takes a result away; and where a submission stands against `submissions.max`.
"""

from datetime import UTC, datetime
from typing import Any

from unicon.db.tables import Grading, Submission
from unicon.domain.grading import GradingStatus, Place
from unicon.services.grading import place_of
from unicon.services.results.scores import State, counted, usable

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
REASON = "The checker cannot be mended."


def _attempt(
    attempt: int, status: str, result: dict[str, Any] | None = None, reason: str | None = None
) -> Grading:
    return Grading(
        attempt=attempt,
        status=GradingStatus(status),
        result=result,
        automatic=False,
        queued_at=NOW,
        dispatched_at=None,
        cancel_reason=reason,
    )


def _place(rows: list[Grading]) -> Place:
    return place_of(Submission(gradings=rows))


def test_a_regrade_after_a_system_error_holds_the_last_result() -> None:
    first = _attempt(1, "done", {"stopped": None})
    rows = [first, _attempt(2, "system_error"), _attempt(3, "queued")]

    read = usable(rows)

    assert (read.state, read.row) == (State.CANDIDATE, first)
    assert counted(rows) is first
    assert _place(rows) is not Place.DELAYED


def test_a_regrade_of_a_finished_attempt_holds_that_attempt() -> None:
    first = _attempt(1, "done", {"stopped": None})

    read = usable([first, _attempt(2, "queued")])

    assert (read.state, read.row) == (State.CANDIDATE, first)


def test_a_system_error_never_takes_a_result_away() -> None:
    first = _attempt(1, "done", {"stopped": None})
    rows = [first, _attempt(2, "system_error"), _attempt(3, "system_error")]

    read = usable(rows)

    assert (read.state, read.row) == (State.CANDIDATE, first)
    assert _place(rows) is not Place.DELAYED


def test_a_managers_cancel_after_a_result_keeps_the_result() -> None:
    first = _attempt(1, "done", {"stopped": None})
    rows = [first, _attempt(2, "cancelled", reason=REASON)]

    read = usable(rows)

    assert (read.state, read.row) == (State.CANDIDATE, first)
    assert counted(rows) is first


def test_a_managers_cancel_voids_only_a_submission_that_never_had_a_result() -> None:
    cancelled = _attempt(2, "cancelled", reason=REASON)
    rows = [_attempt(1, "system_error"), cancelled]

    read = usable(rows)

    assert (read.state, read.row) == (State.VOID, None)
    assert counted(rows) is cancelled


def test_a_newer_result_replaces_an_earlier_one_even_a_better_one() -> None:
    right = {"schema_version": 6, "runs": [{"id": "r1", "reports": {"score": 1}}]}
    wrong = {"schema_version": 6, "runs": [{"id": "r1", "reports": {"score": 0}}]}
    newer = _attempt(3, "done", wrong)
    rows = [_attempt(1, "done", right), _attempt(2, "system_error"), newer]

    read = usable(rows)

    assert (read.state, read.row) == (State.CANDIDATE, newer)


def test_a_submission_with_no_result_is_pending_while_graded_or_failed() -> None:
    failed = [_attempt(1, "system_error")]
    retried = [_attempt(1, "system_error"), _attempt(2, "running")]

    assert usable(failed) == usable(retried)
    assert usable(failed).state is State.GRADING
    assert _place(failed) is Place.DELAYED
    assert _place(retried) is not Place.DELAYED


def test_a_submission_ended_over_the_limit_is_void_and_holds_no_place() -> None:
    over = _attempt(2, "over_limit")
    rows = [_attempt(1, "system_error"), over]

    read = usable(rows)

    assert (read.state, read.row) == (State.VOID, None)
    assert _place(rows) is not Place.DELAYED
    assert _place(rows) is Place.NONE


def test_where_a_submission_stands_against_the_most() -> None:
    graded = [_attempt(1, "done", {"stopped": None}), _attempt(2, "system_error")]
    waiting = [_attempt(1, "queued")]
    failed = [_attempt(1, "system_error")]
    cancelled = [_attempt(1, "cancelled", reason=REASON)]

    assert _place(graded) is Place.HOLDS
    assert _place(waiting) is Place.HOLDS
    assert _place(failed) is Place.DELAYED
    assert _place(cancelled) is Place.NONE

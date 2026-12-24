"""The check after a load says so when something was lost, made twice, graded
twice or scored wrong, and says nothing when all is well."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.crowd.ledger import Held, Sent, differences, points_differ, skipped
from tests.load.measure import megabytes

SENT = Sent("ann", "part1", "k1", 7, first_sent=100, answered=103, number=1)
HELD = Held("k1", 1, at=101, done=1, failed=0, unfinished=0, score="7")


def test_all_is_well() -> None:
    assert differences([SENT], [HELD]) == []


def test_a_failed_attempt_before_the_result_is_no_harm() -> None:
    assert differences([SENT], [replace(HELD, failed=1)]) == []


def test_a_submit_the_site_never_took_is_not_lost() -> None:
    assert differences([replace(SENT, number=None)], []) == []


def test_one_with_no_answer_that_is_there_all_the_same_is_well() -> None:
    assert differences([replace(SENT, number=None)], [HELD]) == []


@pytest.mark.parametrize(
    ("kept", "told"),
    [
        ([], "LOST"),
        ([HELD, replace(HELD, number=2)], "made 2 times"),
        ([replace(HELD, number=2)], "kept as number 2"),
        ([replace(HELD, done=2)], "2 results"),
        ([replace(HELD, done=0, failed=2)], "2 failed attempts"),
        ([replace(HELD, done=0, unfinished=1)], "1 unfinished"),
        ([replace(HELD, score="6")], "scored 6, not 7"),
        ([replace(HELD, at=400)], "its time is 300 s after"),
        ([HELD, replace(HELD, key="k2")], "nobody sent it"),
    ],
)
def test_what_went_wrong_is_said(kept: list[Held], told: str) -> None:
    [said] = differences([SENT], kept)

    assert told in said


def test_points_are_the_best_of_each_task_added_up() -> None:
    sent = [SENT, replace(SENT, right=4), replace(SENT, task="part2", right=2)]

    assert points_differ(sent, {"ann": "a"}, {"a": 9}) == []
    assert points_differ(sent, {"ann": "a"}, {"a": 7}) == ["ann has 7 points, not 9"]
    assert points_differ(sent, {"ann": "a"}, {}) == ["ann has None points, not 9"]


def test_a_number_nobody_got_is_said() -> None:
    assert skipped([replace(SENT, number=2), SENT]) == []
    assert skipped([SENT, replace(SENT, number=3)]) == ["ann, part1: numbered [1, 3]"]


@pytest.mark.parametrize(
    ("written", "expected"),
    [("212.5MiB / 7.746GiB", 212.5), ("1.5GiB / 7.7GiB", 1536), ("512KiB / 1GiB", 0.5)],
)
def test_dockers_sizes_are_read(written: str, expected: float) -> None:
    assert megabytes(written) == expected

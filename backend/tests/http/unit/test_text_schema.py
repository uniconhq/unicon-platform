"""A served answer may carry a text value, an outcome value, a text cell,
an outcome cell and a check that never began.
"""

from datetime import UTC, datetime

from unicon.http.schemas.leaderboards import LeaderboardCell
from unicon.http.schemas.publications import FailedCheck, Publication
from unicon.http.schemas.submissions import RunValue


def test_a_text_value_a_text_cell_and_an_unchecked_check_validate() -> None:
    value = RunValue.model_validate(
        {
            "name": "first_failed",
            "number": None,
            "text": "WA",
            "waiting": False,
            "self_reported": False,
        }
    )
    verdict = RunValue.model_validate(
        {
            "name": "first_verdict",
            "number": None,
            "outcome": {"word": "accepted", "colour": "green"},
            "waiting": False,
            "self_reported": False,
        }
    )
    cell = LeaderboardCell.model_validate(
        {
            "column": "medal",
            "number": None,
            "text": "gold",
            "hidden": False,
            "counted": None,
            "waiting": None,
        }
    )
    word = LeaderboardCell.model_validate(
        {
            "column": "verdict",
            "number": None,
            "outcome": {"word": "accepted", "colour": "green"},
            "hidden": False,
            "counted": None,
            "waiting": None,
        }
    )
    publication = Publication.model_validate(
        {
            "number": 1,
            "version": "1",
            "grading_changed": False,
            "changes": [],
            "at": datetime(2026, 1, 1, tzinfo=UTC),
            "check": "unchecked",
        }
    )

    failed = FailedCheck.model_validate(
        {
            "index": 1,
            "failing": ["first_failed is none, not WA."],
            "runs": [],
            "steps": {},
            "values": {"first_failed": "none", "total": 40},
            "error": None,
        }
    )

    assert (value.text, cell.text, publication.check) == ("WA", "gold", "unchecked")
    assert verdict.text is None
    assert verdict.outcome is not None
    assert (verdict.outcome.word, verdict.outcome.colour) == ("accepted", "green")
    assert failed.values == {"first_failed": "none", "total": "40"}
    assert (cell.outcome, word.text) == (None, None)
    assert word.outcome is not None
    assert (word.outcome.word, word.outcome.colour) == ("accepted", "green")

"""What a contestant is answered with is what forge gives and nothing more: a
grading carries its runs as forge shows them and when it reveals, its
numbers as exact decimal strings and its text as text, a submission's inputs
are read leniently from its `submission.json`, and a file's download is
named after the file, quoted when its name is not plain.
"""

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

import pytest
from forge.api.submissions import GradingStatus, Result, SubmissionState, ValueShown
from forge.api.submissions import SubmittedFiles as SubmittedFilesRecord
from forge.api.types import TaskId

from unicon.api.door import attachment
from unicon.api.downloads import submitted
from unicon.schemas.submissions import OrganisedResult, SubmittedFiles
from unicon.schemas.submissions import Result as ResultAnswer

GRADING = uuid.UUID("0192f4a4-7b7e-7000-8000-000000000001")
REVEAL = datetime(2026, 9, 26, 15, tzinfo=UTC)


def test_a_grading_being_run_carries_its_status_alone() -> None:
    result = Result(GRADING, 2, SubmissionState.GRADING)

    answer = ResultAnswer.model_validate(result, from_attributes=True).model_dump(mode="json")

    assert answer == {
        "id": str(GRADING),
        "attempt": 2,
        "status": "grading",
        "reason": None,
        "limit": None,
        "runs": [],
        "reveal_at": None,
        "run_values": [],
        "once": {"reports": {}, "outcomes": {}, "texts": {}},
        "compiled": None,
        "inputs": {},
    }


def test_a_grading_staff_cancelled_carries_their_sentence() -> None:
    result = Result(GRADING, 1, SubmissionState.CANCELLED, "Not counted.")

    answer = ResultAnswer.model_validate(result, from_attributes=True).model_dump(mode="json")

    assert (answer["status"], answer["reason"], answer["runs"]) == (
        "cancelled",
        "Not counted.",
        [],
    )


def test_a_grading_carries_each_run_with_exact_numbers_outcomes_texts_and_reveal() -> None:
    run = {
        "group": "sample_tests",
        "place": 1,
        "key": {"input": {"file": "samples/1.in"}, "seed": 2},
        "reports": [
            {"title": "Run time", "unit": "ms", "number": 12},
            {"title": "Memory used", "unit": "KB", "number": Decimal("2048")},
        ],
        "outcomes": [
            {"title": "Verdict", "word": "accepted", "colour": "green"},
            {"title": "How it ended", "word": "stopped", "colour": "grey"},
        ],
        # An entrant is sent where a text is, never the output holding it.
        "texts": {"log": {}, "detail": {}},
    }
    result = Result(GRADING, 1, SubmissionState.GRADED, runs=(run,), reveal_at=REVEAL)

    answer = ResultAnswer.model_validate(result, from_attributes=True).model_dump(mode="json")

    assert answer["reveal_at"] == "2026-09-26T15:00:00Z"
    assert answer["runs"] == [
        {
            "group": "sample_tests",
            "place": 1,
            "id": None,
            "dropped": False,
            "key": {"input": {"file": "samples/1.in"}, "seed": 2},
            "state": None,
            "reports": [
                {"title": "Run time", "unit": "ms", "number": "12"},
                {"title": "Memory used", "unit": "KB", "number": "2048"},
            ],
            "outcomes": [
                {"word": "accepted", "colour": "green", "title": "Verdict"},
                {"word": "stopped", "colour": "grey", "title": "How it ended"},
            ],
            "texts": {
                "log": {"output": None, "name": None},
                "detail": {"output": None, "name": None},
            },
        }
    ]


def test_a_run_is_served_with_only_the_fields_its_entry_names() -> None:
    # #566: a run entry names its fields, so a run may show none of its
    # outputs.
    run = {
        "group": "sample_tests",
        "place": 2,
        "key": {"input": {"file": "samples/2.in"}},
        "reports": [],
        "texts": {},
    }
    result = Result(
        GRADING,
        1,
        SubmissionState.GRADED,
        runs=(run,),
        inputs={"time_limit": 2, "header": {"file": "include/grid.h"}},
    )

    answer = ResultAnswer.model_validate(result, from_attributes=True).model_dump(mode="json")

    [served] = answer["runs"]
    assert (served["group"], served["place"]) == ("sample_tests", 2)
    assert (served["reports"], served["outcomes"], served["texts"]) == ([], [], {})
    assert answer["inputs"] == {"time_limit": 2, "header": {"file": "include/grid.h"}}


def test_a_gradings_values_once_and_compiled_are_served_exactly() -> None:
    log = {"output": "0192f4a4-7b7e-7000-8000-000000000002", "name": "log"}
    run = {
        "group": "all",
        "place": 1,
        "id": "3",
        "key": {},
        "reports": [],
        "texts": {"verdict": log},
    }
    result = Result(
        GRADING,
        1,
        GradingStatus.DONE,
        runs=(run, {**run, "place": 2, "id": "9", "state": "system_error", "dropped": True}),
        run_values=(
            ValueShown("score", Fraction(1, 3), False, True, "always", ("3",), ("tests",), ()),
            ValueShown("late", None, True, False),
            ValueShown("first_failed", None, False, False, "always", (), (), (), "WA"),
            ValueShown(
                "first_verdict",
                None,
                False,
                False,
                "always",
                (),
                (),
                (),
                outcome={"word": "accepted", "colour": "green"},
            ),
            ValueShown(
                "mean",
                None,
                False,
                False,
                "always",
                (),
                (),
                (),
                error="The program of mean ended crashed.",
            ),
        ),
        once={
            "reports": {"setup_ms": 40},
            "outcomes": {"built": {"word": "finished", "colour": "green"}},
            "texts": {"log": log},
        },
        compiled=1,
        facts={"seconds_late": Fraction(1800), "compiled": Fraction(1)},
    )

    answer = OrganisedResult.model_validate(result, from_attributes=True).model_dump(mode="json")

    assert answer["run_values"] == [
        {
            "name": "score",
            "number": "0." + "3" * 30,
            "text": None,
            "outcome": None,
            "waiting": False,
            "self_reported": True,
            "show": "always",
            "runs": ["3"],
            "values": ["tests"],
            "facts": [],
            "error": None,
        },
        {
            "name": "late",
            "number": None,
            "text": None,
            "outcome": None,
            "waiting": True,
            "self_reported": False,
            "show": None,
            "runs": None,
            "values": None,
            "facts": None,
            "error": None,
        },
        {
            "name": "first_failed",
            "number": None,
            "text": "WA",
            "outcome": None,
            "waiting": False,
            "self_reported": False,
            "show": "always",
            "runs": [],
            "values": [],
            "facts": [],
            "error": None,
        },
        {
            "name": "first_verdict",
            "number": None,
            "text": None,
            "outcome": {"word": "accepted", "colour": "green"},
            "waiting": False,
            "self_reported": False,
            "show": "always",
            "runs": [],
            "values": [],
            "facts": [],
            "error": None,
        },
        {
            "name": "mean",
            "number": None,
            "text": None,
            "outcome": None,
            "waiting": False,
            "self_reported": False,
            "show": "always",
            "runs": [],
            "values": [],
            "facts": [],
            "error": "The program of mean ended crashed.",
        },
    ]
    assert answer["runs"][0]["texts"] == {"verdict": log}
    assert answer["runs"][0]["key"] == {}
    assert [(each["state"], each["dropped"]) for each in answer["runs"]] == [
        (None, False),
        ("system_error", True),
    ]
    assert answer["once"] == {
        "reports": {"setup_ms": "40"},
        "outcomes": {"built": {"word": "finished", "colour": "green"}},
        "texts": {"log": log},
    }
    assert (answer["compiled"], answer["facts"]) == (1, {"seconds_late": "1800", "compiled": "1"})


def test_numbers_are_served_as_exact_decimals_and_text_stays_text() -> None:
    run = {
        "group": "all",
        "place": 1,
        "key": {},
        "reports": [
            {"title": "loss", "number": Decimal("0.1000000000000000000000000001")},
            {"title": "total", "number": 10**20},
        ],
    }
    result = Result(
        GRADING,
        1,
        SubmissionState.GRADED,
        runs=(run,),
        run_values=(ValueShown("label", None, False, False, text="12.5"),),
    )

    served = json.loads(ResultAnswer.model_validate(result, from_attributes=True).model_dump_json())

    assert served["runs"][0]["reports"] == [
        {"title": "loss", "unit": None, "number": "0.1000000000000000000000000001"},
        {"title": "total", "unit": None, "number": "100000000000000000000"},
    ]
    [label] = served["run_values"]
    assert (label["number"], label["text"]) == (None, "12.5")


def test_a_submissions_inputs_are_read_leniently_each_file_with_its_address() -> None:
    at = "/-/downloads/acme/spring/sum/3"
    record = SubmittedFilesRecord(
        TaskId("acme/spring/sum"),
        3,
        {
            # An address in the file itself is never served as one.
            "code": {"files": ["files/code/main.py", 7, {"path": "x", "href": "https://x.test"}]},
            "language": {"value": "python"},
            "alpha": {"value": 0.5},
            "ratio": {"value": Decimal("0.123456789012345678901234567891")},
            "odd": ["not", "an", "object"],
            "weights": {"files": "files/weights/model.bin", "value": {"nested": True}},
            "route": {"parts": {"1": {"files": ["files/route/1/a.txt", 3]}, "3": {"value": 7}}},
            "tour": {"parts": {"1": "not an object", "2": {"value": True}}},
            "broken": {"parts": ["files/broken/1/a.txt"]},
        },
    )

    addressed = SubmittedFilesRecord(record.task, record.number, submitted(record.inputs, at))
    answer = SubmittedFiles.model_validate(addressed, from_attributes=True).model_dump(mode="json")

    assert answer == {
        "number": 3,
        "inputs": {
            "code": {
                "files": [{"path": "files/code/main.py", "href": f"{at}/files/code/main.py"}],
                "value": None,
                "parts": None,
            },
            "language": {"files": [], "value": "python", "parts": None},
            "alpha": {"files": [], "value": "0.5", "parts": None},
            "ratio": {"files": [], "value": "0.123456789012345678901234567891", "parts": None},
            "odd": {"files": [], "value": None, "parts": None},
            "weights": {"files": [], "value": None, "parts": None},
            "route": {
                "files": [],
                "value": None,
                "parts": {
                    "1": {
                        "files": [
                            {"path": "files/route/1/a.txt", "href": f"{at}/files/route/1/a.txt"}
                        ],
                        "value": None,
                    },
                    "3": {"files": [], "value": "7"},
                },
            },
            "tour": {"files": [], "value": None, "parts": {"2": {"files": [], "value": True}}},
            "broken": {"files": [], "value": None, "parts": None},
        },
    }


@pytest.mark.parametrize(
    ("path", "header"),
    [
        ("files/code/main.py", 'attachment; filename="main.py"'),
        ("files/notes/my notes.txt", "attachment; filename*=UTF-8''my%20notes.txt"),
        ('files/notes/"x";.txt', "attachment; filename*=UTF-8''%22x%22%3B.txt"),
        ("files/notes/résumé.pdf", "attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf"),
    ],
    ids=["plain", "a space", "quotes", "not ascii"],
)
def test_a_download_is_named_after_the_file(path: str, header: str) -> None:
    assert attachment(path) == header

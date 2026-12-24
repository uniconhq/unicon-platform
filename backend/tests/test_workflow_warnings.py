"""What a workflow is warned of: a contestant's program given all its checker
compares with, and one whose output no score depends on."""

from collections.abc import Callable
from typing import Any

import pytest

from tests.conftest import RUN_WORKFLOWS
from unicon.domain.primitives import exec_declaration
from unicon.domain.workflow_definition import run_workflow_of
from unicon.domain.workflow_warnings import workflow_warnings
from unicon.domain.yaml_models import load_mapping
from unicon.testing import check_written

CLASSIC = "unicon/classic@v6"
UNREAD = "No score depends on what solution prints."
Change = Callable[[dict[str, Any]], object]


def warned(ref: str = CLASSIC, change: Change = lambda given: None) -> list[tuple[Any, str]]:
    given = load_mapping("the workflow", (RUN_WORKFLOWS[ref] / "request.yaml").read_bytes())
    change(given)
    flat, checked = check_written(run_workflow_of(given), {"unicon/exec": exec_declaration()}, None)
    assert checked.problems == []
    return [(each["path"], each["message"]) for each in workflow_warnings(flat, checked)]


def leak(files: str, them: str = "it") -> tuple[Any, str]:
    return (
        ("steps", 0, "with", "data"),
        f"solution is given {files}, so a contestant's program can copy {them}. Remove {them}, "
        f"unless contestants may know {them}.",
    )


def data(given: dict[str, Any], step: int) -> dict[str, str]:
    found: dict[str, str] = given["steps"][step]["with"]["data"]
    return found


ANSWER = {"answer": "${{ inputs.answer }}"}
INPUT = {"input": "${{ inputs.input }}"}


@pytest.mark.parametrize("ref", RUN_WORKFLOWS)
def test_no_ready_made_workflow_is_warned_of(ref: str) -> None:
    assert warned(ref) == []


def test_an_answer_given_to_the_contestants_program_is_warned_of() -> None:
    assert warned(change=lambda given: data(given, 0).update(ANSWER)) == [leak("answer")]

    def both(given: dict[str, Any]) -> None:
        data(given, 0).update(ANSWER)
        data(given, 1).update(INPUT)

    assert warned(change=both) == [leak("answer and input", "them")]


def test_a_checker_reading_what_the_contestant_may_know_is_not_warned_of() -> None:
    def only_the_input(given: dict[str, Any]) -> None:
        del given["inputs"]["answer"]
        given["steps"][1]["with"]["data"] = {"output": "${{ steps.solution.output }}", **INPUT}

    def settings(given: dict[str, Any]) -> None:
        given["inputs"]["settings"] = {"type": "file"}
        for step in (0, 1):
            data(given, step)["settings"] = "${{ inputs.settings }}"

    def its_own_answers(given: dict[str, Any]) -> None:
        settings(given)
        del given["inputs"]["answer"]
        data(given, 1)["answer"] = "${{ workflow.answers.txt }}"

    # A checker reading the input too, one with nothing else to read, one
    # sharing a settings file, and one whose answers are the workflow's.
    changes: list[Change] = [
        lambda given: data(given, 1).update(INPUT),
        only_the_input,
        settings,
        its_own_answers,
    ]
    for change in changes:
        assert warned(change=change) == []


def test_what_the_contestants_program_prints_going_nowhere_is_warned_of() -> None:
    def verdict_left_out(given: dict[str, Any]) -> None:
        del given["outputs"]["verdict"], given["outputs"]["score"]

    changes: list[Change] = [lambda given: data(given, 1).pop("output"), verdict_left_out]
    for change in changes:
        assert warned(change=change) == [(("steps", 0), UNREAD)]


def test_a_workflow_that_only_measures_a_program_is_not_warned_of() -> None:
    def measured(given: dict[str, Any]) -> None:
        del given["steps"][1], given["inputs"]["answer"]
        del given["outputs"]["verdict"], given["outputs"]["score"]

    assert warned(change=measured) == []

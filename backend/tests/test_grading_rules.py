"""The rules a grading run keeps to, without a database: the contract files'
examples, a pipeline's wall clock, and which delayed submissions still have
room under a task's `submissions.max`.
"""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from unicon.domain.contracts import schema_text, violation
from unicon.domain.grading import (
    BASE_WALL,
    STEP_OVERHEAD,
    WALL_CEILING,
    Place,
    room,
    wall_of,
)
from unicon.domain.yaml_models import load_yaml

EXAMPLES = Path(__file__).parent / "fixtures" / "contracts"
EXAMPLE_OF = {
    "result-v6.json": ("result", "result_v6"),
    "submission-v6.json": ("submission", None),
    "primitive-outputs.json": ("primitive", "outputs_file"),
    "primitive-outputs-error.json": ("primitive", "outputs_file"),
    "primitive-v6-outputs-batch.json": ("primitive", "outputs_file"),
    "primitive-v6-programs-outputs-batch.json": ("primitive", "outputs_file"),
    "primitive.yaml": ("primitive", "declaration"),
    "primitive-v6.yaml": ("primitive", "declaration"),
    "primitive-v6-programs.yaml": ("primitive", "declaration"),
    "primitive-v6-programs-limits.yaml": ("primitive", "declaration"),
    "primitive-v6-forms.yaml": ("primitive", "declaration"),
}
"""Each example of a contract file, by the contract and the document of it
it is."""


def _example(name: str) -> object:
    text = (EXAMPLES / name).read_bytes()
    return load_yaml(text) if name.endswith(".yaml") else json.loads(text)


def test_every_example_is_listed() -> None:
    assert sorted(path.name for path in EXAMPLES.iterdir()) == sorted(EXAMPLE_OF)


@pytest.mark.parametrize("name", sorted(EXAMPLE_OF))
def test_each_example_keeps_its_contract(name: str) -> None:
    contract, branch = EXAMPLE_OF[name]
    assert violation(_example(name), contract) is None
    if branch is not None:
        assert violation(_example(name), contract, branch) is None


@pytest.mark.parametrize(
    ("name", "kept"),
    [("log", True), ("judge.feedback", True), ("judge.x.y", False), ("Judge.x", False)],
)
def test_a_text_is_named_by_its_output_or_a_programs(name: str, kept: bool) -> None:
    example = json.loads((EXAMPLES / "result-v6.json").read_text("utf-8"))
    example["once"]["texts"]["log"]["name"] = name
    assert (violation(example, "result", "result_v6") is None) is kept


def test_a_results_outcome_is_an_outcome_word_as_the_primitive_contract_says() -> None:
    example = json.loads((EXAMPLES / "result-v6.json").read_text("utf-8"))
    example["once"]["outcomes"]["solution"] = "Finished"
    assert violation(example, "result", "result_v6") == (
        "at once/outcomes/solution: 'Finished' does not match '^[a-z][a-z_]*$'"
    )
    assert violation(example, "result") is not None


def test_a_document_that_breaks_a_contract_says_where() -> None:
    assert violation({"schema_version": 6}, "result") == (
        "at the top: 'runs' is a required property"
    )
    with pytest.raises(ValueError):
        schema_text("verdict")


def test_the_wall_clock_is_the_steps_limits_with_a_margin_for_each() -> None:
    assert wall_of([60_000, 20_000]) == 60 + 20 + 60 + 2 * 15
    assert wall_of([1]) == 1 + 60 + 15
    assert (timedelta(seconds=60), timedelta(seconds=15)) == (BASE_WALL, STEP_OVERHEAD)
    assert timedelta(minutes=25) == WALL_CEILING


HOLDS, DELAYED, NONE = Place.HOLDS, Place.DELAYED, Place.NONE


def test_a_delayed_submission_is_graded_again_while_the_places_held_leave_room() -> None:
    places = {1: HOLDS, 2: DELAYED, 3: NONE}

    assert room(places, 2, [2]) == {2}
    assert room(places, 1, [2]) == set()
    # Over the limit, it is taken again once there is room.
    assert room({1: HOLDS, 2: NONE}, 2, [2]) == {2}


def test_the_earliest_delayed_submissions_take_the_room_left() -> None:
    places = {1: HOLDS, 2: DELAYED, 3: DELAYED, 4: DELAYED}

    # One place left: the later one asked for alone is refused, its place
    # kept for the earlier delayed one's own retry.
    assert room(places, 2, [3]) == set()
    assert room(places, 2, [2]) == {2}
    # Two left, asked for together: the two made first.
    assert room(places, 3, [2, 3, 4]) == {2, 3}
    # One over the limit made before a delayed one comes first too.
    assert room({1: NONE, 2: DELAYED}, 1, [1, 2]) == {1}


def test_a_submission_waiting_for_its_result_holds_its_place() -> None:
    assert room({1: HOLDS, 2: HOLDS, 3: DELAYED}, 2, [3]) == set()

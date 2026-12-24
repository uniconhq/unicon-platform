"""A task's entry added to `contest.yaml`, taken out of it and marked
withdrawn, every other setting left as it was.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from unicon.domain.contest_entries import NoEntry, with_entry, with_withdrawn, without_entry
from unicon.domain.definitions import parse_contest
from unicon.domain.yaml_models import InvalidDefinition, load_yaml

HEAD = (
    "name: Spring 2026\n"
    "start: 2026-10-01T10:00:00Z\n"
    "end: 2026-10-01T15:00:00Z\n"
    "state: draft\n"
    "visibility: signed-in\n"
)
THREE = (
    HEAD + "tasks:  # In the order contestants see them.\n"
    "  - id: product\n"
    "    marks: 5\n"
    "  - id: sum\n"
    "    due: 2026-10-01T12:00:00Z\n"
    "  - {id: max, marks: 2}\n"
    "\n"
    "leaderboards:\n"
    "  standings: {audience: {who: everyone}}\n"
)


def settings(content: bytes | None) -> dict[str, Any]:
    assert content is not None
    read = load_yaml(content)
    assert isinstance(read, dict)
    return read


@pytest.mark.parametrize(
    ("tasks", "before"),
    [
        ("", []),
        ("tasks: []  # none yet\n", []),
        ("tasks:\n    - id: product\n      marks: 5\n", [{"id": "product", "marks": 5}]),
        ("tasks: [{id: product, marks: 5}]\n", [{"id": "product", "marks": 5}]),
    ],
)
def test_a_task_is_added_last_however_the_list_is_written(tasks: str, before: list[object]) -> None:
    content = (HEAD + tasks + "leaderboards: {}\n").encode()

    updated = settings(with_entry(content, "sum"))

    assert updated == {**settings(content), "tasks": [*before, {"id": "sum"}]}


def test_in_a_published_contest_a_new_task_opens_and_closes_at_the_end() -> None:
    updated = with_entry(HEAD.replace("state: draft", "state: published").encode(), "sum")

    assert updated is not None
    [entry] = parse_contest(updated).tasks
    end = datetime(2026, 10, 1, 15, tzinfo=UTC)
    assert (entry.release_at, entry.closes) == (end, end)


def test_a_name_yaml_reads_as_something_else_stays_a_name() -> None:
    assert settings(with_entry(HEAD.encode(), "123"))["tasks"] == [{"id": "123"}]


def test_a_task_the_list_holds_already_leaves_the_file_alone() -> None:
    assert with_entry(THREE.encode(), "sum") is None


def test_a_file_that_is_not_a_contest_yaml_is_refused() -> None:
    with pytest.raises(InvalidDefinition):
        with_entry(b"name: [\n", "sum")
    with pytest.raises(InvalidDefinition):
        with_entry((HEAD + "submissions_closed: false\n").encode(), "sum")


def test_a_task_named_as_a_leaderboard_is_not_added() -> None:
    with pytest.raises(InvalidDefinition):
        with_entry(THREE.encode(), "standings")


def test_a_removed_entry_leaves_the_rest_and_the_letters_after_it_move_up() -> None:
    updated = without_entry(THREE.encode(), "sum")

    before = settings(THREE.encode())
    assert settings(updated) == {**before, "tasks": [before["tasks"][0], before["tasks"][2]]}
    assert updated is not None
    assert parse_contest(updated).label_of("max") == "B"
    assert without_entry(updated, "sum") is None


def test_a_withdrawn_entry_keeps_its_letter_and_is_put_back_as_it_was() -> None:
    withdrawn = with_withdrawn(THREE.encode(), "sum", True)

    assert withdrawn is not None
    contest = parse_contest(withdrawn)
    assert [entry.withdrawn for entry in contest.tasks] == [False, True, False]
    assert contest.label_of("max") == "C"
    assert with_withdrawn(withdrawn, "sum", True) is None
    assert settings(with_withdrawn(withdrawn, "sum", False)) == settings(THREE.encode())


def test_a_task_the_contest_does_not_list_cannot_be_withdrawn() -> None:
    with pytest.raises(NoEntry):
        with_withdrawn(THREE.encode(), "quotient", True)

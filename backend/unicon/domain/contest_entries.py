"""A task's entry in its contest's `tasks` list, in `contest.yaml`."""

from collections.abc import Callable
from typing import Any

from unicon.domain.definitions import CONTEST_FILE, State, parse_contest, stamp
from unicon.domain.yaml_models import dump_yaml, load_mapping

Entries = list[dict[str, Any]]


class NoEntry(Exception):
    """No entry for the task to edit."""


def with_entry(content: bytes, task: str) -> bytes | None:
    """`contest.yaml` with an entry for `task`, or none when it has one
    already. In a contest already published, the entry also sets `release_at`
    and `closes` at the contest's `end`, so work in progress shows nothing
    until the organisers move them.
    """
    contest = parse_contest(content)
    if contest.entry(task) is not None:
        return None
    entry = {"id": task}
    if contest.state is State.PUBLISHED:
        entry["release_at"] = entry["closes"] = stamp(contest.end)
    updated = _edited(content, lambda entries: [*entries, entry])
    parse_contest(updated)
    return updated


def without_entry(content: bytes, task: str) -> bytes | None:
    """`contest.yaml` with the entry for `task` taken out; none when it has no
    entry. A leaderboard reading the task is refused by the caller
    (`unicon.services.tasks.withdrawing`).
    """
    if parse_contest(content).entry(task) is None:
        return None
    return _edited(content, lambda entries: [each for each in entries if each["id"] != task])


def with_withdrawn(content: bytes, task: str, withdrawn: bool) -> bytes | None:
    """`contest.yaml` with the entry for `task` marked `withdrawn: true`, or,
    not `withdrawn`, with that key taken out of it; none when the entry says
    so already.
    """
    entry = parse_contest(content).entry(task)
    if entry is None:
        raise NoEntry("The contest has no entry for the task.")
    if entry.withdrawn == withdrawn:
        return None

    def marked(each: dict[str, Any]) -> dict[str, Any]:
        rest = {key: value for key, value in each.items() if key != "withdrawn"}
        return {**rest, "withdrawn": True} if withdrawn else rest

    return _edited(
        content,
        lambda entries: [marked(each) if each["id"] == task else each for each in entries],
    )


def _edited(content: bytes, edit: Callable[[Entries], Entries]) -> bytes:
    settings = load_mapping(CONTEST_FILE, content)
    return dump_yaml({**settings, "tasks": edit(settings.get("tasks", []))})

"""What a contest save changes that can move results or standings."""

from datetime import datetime

from unicon.domain.definitions import ContestDefinition, Freeze
from unicon.domain.release import in_words
from unicon.domain.yaml_models import joined


def _time(value: datetime | None) -> str:
    return in_words(value) if value is not None else "no due time"


def _freeze(value: Freeze | None) -> str:
    if value is None:
        return "no freeze"
    until = "a manager ends it" if value.until == "organisers" else in_words(value.until)
    return f"a freeze from {in_words(value.from_)} until {until}"


def contest_changes(before: ContestDefinition, after: ContestDefinition) -> tuple[str, ...]:
    """Compare parsed settings, ignoring spelling, key order and contest text."""
    changes: list[str] = []
    old_tasks = {entry.id: entry for entry in before.tasks}
    new_tasks = {entry.id: entry for entry in after.tasks}
    if before.start != after.start:
        changes.append(
            f"The contest's start moves from {in_words(before.start)} to {in_words(after.start)}, "
            "so the time of every submission is counted again."
        )
    if before.end != after.end:
        kept = sorted(
            name
            for name, new in new_tasks.items()
            if (old := old_tasks.get(name)) is not None
            and not new.withdrawn
            and before.closes_of(old) == after.closes_of(new)
        )
        own = ""
        if kept:
            keep = "keep their" if len(kept) > 1 else "keeps its"
            own = f", but {joined(kept)} {keep} own close"
        changes.append(
            f"The contest's end moves from {in_words(before.end)} to {in_words(after.end)}{own}."
        )
    for name in sorted(old_tasks.keys() | new_tasks.keys()):
        old, new = old_tasks.get(name), new_tasks.get(name)
        if old is None or new is None:
            changes.append(
                f"The task {name} is {'added to' if old is None else 'removed from'} the contest."
            )
            continue
        for label, earlier, later in (
            ("release", before.release_of(old), after.release_of(new)),
            ("due", old.due, new.due),
            ("close", before.closes_of(old), after.closes_of(new)),
        ):
            if earlier != later:
                consequence = (
                    f", so lateness is counted again for every {name} submission"
                    if label == "due"
                    else ""
                )
                changes.append(
                    f"{name}'s {label} moves from {_time(earlier)} to {_time(later)}{consequence}."
                )
        if old.withdrawn != new.withdrawn:
            changes.append(f"The task {name} is {'withdrawn' if new.withdrawn else 'put back'}.")
        if old.marks != new.marks:
            earlier_marks = str(old.marks) if old.marks is not None else "the default"
            later_marks = str(new.marks) if new.marks is not None else "the default"
            changes.append(
                f"{name}'s number of marked submissions changes from "
                f"{earlier_marks} to {later_marks}."
            )
    for name in sorted(before.leaderboards.keys() | after.leaderboards.keys()):
        old_leaderboard, new_leaderboard = (
            before.leaderboards.get(name),
            after.leaderboards.get(name),
        )
        leaderboard = new_leaderboard if new_leaderboard is not None else old_leaderboard
        assert leaderboard is not None
        title = leaderboard.title_or(name)
        if old_leaderboard is None or new_leaderboard is None:
            changes.append(
                f"The {title} leaderboard is {'added' if old_leaderboard is None else 'removed'}."
            )
            continue
        for key, label in (
            ("audience", "audience changes"),
            ("columns", "columns change"),
            ("sort", "ranking changes"),
            ("display", "displayed columns change"),
        ):
            if getattr(old_leaderboard, key) != getattr(new_leaderboard, key):
                changes.append(f"The {title} leaderboard's {label}.")
    if before.freeze != after.freeze:
        changes.append(
            f"The contest changes from {_freeze(before.freeze)} to {_freeze(after.freeze)}."
        )
    return tuple(changes)

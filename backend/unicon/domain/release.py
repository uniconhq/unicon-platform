"""Whether a contestant sees a task and may submit to it, and when its
submissions are late, worked out from `contest.yaml` and the clock on every
read. Nobody releases a task and nothing fires when the moment comes.

A start or a release time counts from its own instant; a close is the first
instant that is closed. `seconds_late` and `seconds` are never stored, so a
changed due or extension changes only the values that read them.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from fractions import Fraction

from unicon.domain.definitions import ContestDefinition, ContestTask, ContestVisibility, State

FILES_ARRIVE = timedelta(minutes=5)
"""How long after its close a task still takes a submission whose files were
all asked for before it: on their way then, and fixed by their SHA-256."""


class Closed(StrEnum):
    """The first of these that applies; `not_approved` is for a person who
    holds no approved row, where the task is otherwise open.
    """

    WITHDRAWN = "withdrawn"
    NOT_RELEASED = "not_released"
    ARCHIVED = "archived"
    CLOSED = "closed"
    NOT_APPROVED = "not_approved"


@dataclass(frozen=True, slots=True)
class Extension:
    """Every task when `tasks` is none."""

    length: timedelta = timedelta(0)
    tasks: frozenset[str] | None = None

    def on(self, task: str) -> timedelta:
        if self.tasks is not None and task not in self.tasks:
            return timedelta(0)
        return self.length


NONE = Extension()


@dataclass(frozen=True, slots=True)
class Openness:
    open: bool
    reason: Closed | None


def released(contest: ContestDefinition, task: str, now: datetime) -> bool:
    entry = contest.entry(task)
    return entry is not None and not entry.withdrawn and reached(contest, task, now)


def reached(contest: ContestDefinition, task: str, now: datetime) -> bool:
    """Withdrawn or not: what contestants have seen of it, which a withdrawal
    does not undo.
    """
    if contest.state is State.DRAFT or now < contest.start:
        return False
    entry = contest.entry(task)
    return entry is not None and now >= contest.release_of(entry)


def withdrawn(contest: ContestDefinition, task: str) -> bool:
    entry = contest.entry(task)
    return entry is not None and entry.withdrawn


def visible(contest: ContestDefinition, task: str, now: datetime) -> bool:
    return released(contest, task, now) and contest.state is not State.ARCHIVED


def due_of(entry: ContestTask, extension: Extension) -> datetime | None:
    return entry.due + extension.on(entry.id) if entry.due is not None else None


def close_of(contest: ContestDefinition, entry: ContestTask, extension: Extension) -> datetime:
    """The first moment the contestant may no longer submit to the task. A
    submission made at this very moment is one whose files were on their way
    (`FILES_ARRIVE`), so it is in time."""
    return contest.closes_of(entry) + extension.on(entry.id)


def openness(
    contest: ContestDefinition, task: str, now: datetime, extension: Extension = NONE
) -> Openness:
    entry = contest.entry(task)
    if entry is not None and entry.withdrawn:
        return Openness(False, Closed.WITHDRAWN)
    if entry is None or not released(contest, task, now):
        return Openness(False, Closed.NOT_RELEASED)
    if contest.state is State.ARCHIVED:
        return Openness(False, Closed.ARCHIVED)
    if now >= close_of(contest, entry, extension):
        return Openness(False, Closed.CLOSED)
    return Openness(True, None)


def seconds_late(due: datetime | None, at: datetime) -> Fraction:
    return _seconds_after(due, at) if due is not None else Fraction(0)


def seconds(start: datetime, at: datetime) -> Fraction:
    """0 before the contest's start."""
    return _seconds_after(start, at)


def _seconds_after(moment: datetime, at: datetime) -> Fraction:
    if at <= moment:
        return Fraction(0)
    return Fraction((at - moment) // timedelta(microseconds=1), 1_000_000)


def in_words(moment: datetime) -> str:
    """In the offset it was written with: `26 September 2026 at 15:00 UTC`,
    or `... at 03:04 UTC+08:00`.
    """
    offset = moment.utcoffset() or timedelta(0)
    zone = "UTC"
    if offset:
        minutes = int(abs(offset).total_seconds()) // 60
        sign = "-" if offset < timedelta(0) else "+"
        zone += f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"
    return f"{moment.day} {moment:%B %Y} at {moment:%H:%M} {zone}"


def reveal_of(
    contest: ContestDefinition, entry: ContestTask, extensions: Iterable[Extension]
) -> datetime:
    longest = max((extension.on(entry.id) for extension in extensions), default=timedelta(0))
    return contest.closes_of(entry) + max(longest, timedelta(0))


def contest_visible_to(
    contest: ContestDefinition,
    *,
    has_session: bool,
    approved: bool,
    is_organiser: bool,
    invited: bool = False,
    waiting: bool = False,
) -> bool:
    """An archived contest is read by the members of its approved
    contestants alone, so archiving lets in nobody a published contest kept
    out: a removed or rejected contestant stays out. `waiting` for
    approval shows a hidden contest itself, and nothing in it.
    """
    if is_organiser:
        return True
    if contest.state is State.ARCHIVED:
        return approved
    if contest.state is not State.PUBLISHED:
        return False
    match contest.visibility:
        case ContestVisibility.EVERYONE:
            return True
        case ContestVisibility.SIGNED_IN:
            return has_session
        case ContestVisibility.HIDDEN:
            return approved or invited or waiting


def leaderboards_visible_to(
    contest: ContestDefinition,
    *,
    has_session: bool,
    approved: bool,
    is_organiser: bool,
    invited: bool = False,
) -> bool:
    """An archived contest's leaderboard for everyone, which is then all they
    read of it, stays with whoever saw the contest before.
    """
    seen = [contest]
    if contest.state is State.ARCHIVED and any(
        each.audience.who == "everyone" for each in contest.leaderboards.values()
    ):
        seen.append(contest.model_copy(update={"state": State.PUBLISHED}))
    return any(
        contest_visible_to(
            each,
            has_session=has_session,
            approved=approved,
            is_organiser=is_organiser,
            invited=invited,
        )
        for each in seen
    )


def has_started(contest: ContestDefinition, now: datetime) -> bool:
    """From then on every save of a task that would publish something new
    asks for confirmation.
    """
    return contest.state is State.PUBLISHED and now >= contest.start

"""A leaderboard as one viewer reads it: its columns' headers and its rows, each
row's cells hidden where the viewer may not see what they read, ranked by the
keys the viewer is shown, and cut to the leaderboard's audience, never stored.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from fractions import Fraction

from unicon.domain.blocks.bounds import Bounds
from unicon.domain.blocks.catalogue import MARKED, SHOWN_FACTS
from unicon.domain.blocks.leaderboard_evaluate import Cell, Submitted
from unicon.domain.blocks.leaderboard_shape_check import ColumnRef, LeaderboardsCheck
from unicon.domain.definitions import Freeze, Leaderboard, LeaderboardAudience, Scoring
from unicon.domain.names import WorkspaceOwner
from unicon.domain.run_showing import ValueShown
from unicon.domain.run_task import listed as listed_at


@dataclass(frozen=True, slots=True)
class Header:
    """`at_least` and `at_most` are both none unless both are known. Only
    organisers are told the bounds."""

    name: str
    decimals: int | None = None
    at_least: Fraction | None = None
    at_most: Fraction | None = None
    self_reported: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Counted:
    task: str
    number: int


@dataclass(frozen=True, slots=True)
class LeaderboardCell:
    """`hidden` is told as its counts are, so a cell with no number on
    another row says no more. `counted` and `waiting` are empty unless
    told."""

    column: str
    number: Fraction | None
    counted: tuple[Counted, ...] = ()
    waiting: tuple[Counted, ...] = ()
    hidden: bool = False
    text: str | None = None
    outcome: Mapping[str, str] | None = None


@dataclass(frozen=True, slots=True)
class LeaderboardViewRow:
    """`told` holds on the viewer's own row and for organisers; `grading` is 0
    unless told."""

    owner: WorkspaceOwner
    name: str
    place: int | None
    cells: tuple[LeaderboardCell, ...]
    frozen: int = 0
    told: bool = True
    grading: int = 0

    def cell(self, column: str) -> LeaderboardCell | None:
        return next((each for each in self.cells if each.column == column), None)


@dataclass(frozen=True, slots=True)
class LeaderboardView:
    key: str
    title: str
    audience: LeaderboardAudience
    headers: tuple[Header, ...]
    sort: tuple[tuple[str, str], ...]
    rows: tuple[LeaderboardViewRow, ...]
    dropped: tuple[str, ...] = ()
    frozen_from: datetime | None = None
    as_organiser: bool = False


@dataclass(frozen=True, slots=True)
class Viewer:
    """An organiser, here an observer of the contest or above, reads every
    leaderboard, every row and every cell at once, with no freeze."""

    as_organiser: bool = False
    own: WorkspaceOwner | None = None


ORGANISER = Viewer(as_organiser=True)


@dataclass(frozen=True, slots=True)
class Loaded:
    made: datetime
    results: Submitted


@dataclass(frozen=True, slots=True)
class Row:
    owner: WorkspaceOwner
    name: str
    cells: Mapping[ColumnRef, Cell]
    frozen: Mapping[str, int] = field(default_factory=dict)
    grading: Mapping[str, int] = field(default_factory=dict)


UNSCORED = (1, Fraction(0))
"""Sorts after every number."""


def _unscored(order: tuple[object, ...]) -> bool:
    """Such a row is listed last and given no place, and no top's ties reach
    past it."""
    return bool(order) and all(key == UNSCORED for key in order)


def sees(leaderboard: Leaderboard, viewer: Viewer) -> bool:
    who = leaderboard.audience.who
    return (
        viewer.as_organiser
        or who == "everyone"
        or (who == "contestants" and viewer.own is not None)
    )


def frozen_since(freeze: Freeze | None, now: datetime, ended: bool) -> datetime | None:
    """`ended` says a manager ended the freeze early; none when nothing is
    frozen now."""
    if freeze is None or ended or now < freeze.from_:
        return None
    if not isinstance(freeze.until, str) and now >= freeze.until:
        return None
    return freeze.from_


def as_frozen(
    lists: Mapping[str, Sequence[Loaded]],
    since: datetime | None,
    entered: Mapping[str, Collection[str]],
) -> tuple[dict[str, list[Submitted]], dict[str, int]]:
    """`marked` and values reading an entered mark are hidden: a pick
    there may take another submission than the contestant's own row does, and
    its mark would tell what a cell hidden from the contestant chose."""
    found: dict[str, list[Submitted]] = {}
    frozen: dict[str, int] = {}
    for task, listed in lists.items():
        if since is None:
            found[task] = [each.results for each in listed]
            continue
        # One at the freeze's very start is of a task that closed then.
        kept = [each.results for each in listed if each.made <= since]
        hide = {MARKED, *entered.get(task, ())}
        found[task] = [replace(each, hidden=each.hidden | hide) for each in kept]
        frozen[task] = len(listed) - len(kept)
    return found, frozen


def still_grading(lists: Mapping[str, Sequence[Submitted]]) -> dict[str, int]:
    return {task: sum(1 for each in listed if each.waiting) for task, listed in lists.items()}


def listed_now(scoring: Scoring, times: Collection[str]) -> tuple[frozenset[str], bool]:
    """A value reading an entered mark is among them, since a cell reads a
    mark only on a submission it counted."""
    values = listed_at(scoring.show, "values", times)
    outputs = listed_at(scoring.show, "outputs", times)
    return frozenset(name for name in scoring.values if name in values), any(
        name in SHOWN_FACTS for name in outputs
    )


def counted_in(
    found: Sequence[LeaderboardView], task: str, cells: Collection[ColumnRef] | None = None
) -> dict[WorkspaceOwner, dict[int, tuple[tuple[str, str], ...]]]:
    """What each cell is told counting, so a hidden cell, and a row whose
    counts are not told, count nothing."""
    counted: dict[WorkspaceOwner, dict[int, tuple[tuple[str, str], ...]]] = {}
    for leaderboard in found:
        for row in leaderboard.rows:
            for cell in row.cells:
                if cells is not None and (leaderboard.key, cell.column) not in cells:
                    continue
                for each in cell.counted:
                    if each.task != task:
                        continue
                    by = counted.setdefault(row.owner, {}).setdefault(each.number, ())
                    counted[row.owner][each.number] = (*by, (leaderboard.key, cell.column))
    return counted


def entries_open(number: int, shown: Collection[int]) -> bool:
    """Whether the marks entered for a contestant's submission count in what
    they are served: only once a cell shown to them counted it, before the
    reveal or after it. A submission no shown cell counted never opens,
    since one opening when no cell counted it would leave the one a hidden
    cell chose as the one with no mark."""
    return number in shown


def alone(checked: LeaderboardsCheck, task: str) -> frozenset[ColumnRef]:
    """The columns reading the results of `task` and of no other task: their
    choices tell nothing of another task."""
    tasks, _ = _what_columns_read(checked)
    return frozenset(column for column, read in tasks.items() if read == {task})


def results_seen(
    number: int,
    own: Mapping[str, Fraction],
    values: Sequence[ValueShown],
    compiled: int | None,
    every: Collection[str],
    listed: Collection[str],
    compiled_listed: bool,
    passed: frozenset[str] = frozenset(),
) -> Submitted:
    """A value the task shows its contestant is no longer secret. A value
    `listed` now that is not shown waits on runs still running or faulted,
    so it is waiting rather than hidden: none tells which rows still grade.
    Every other value is held back."""
    numbers = dict(own)
    texts: dict[str, str] = {}
    colours: dict[str, str] = {}
    waiting: set[str] = set()
    for value in values:
        if value.waiting:
            waiting.add(value.name)
        elif value.number is not None:
            numbers[value.name] = value.number
        elif value.text is not None:
            texts[value.name] = value.text
        elif value.outcome is not None:
            texts[value.name] = value.outcome["word"]
            colours[value.name] = value.outcome["colour"]
    shown = {value.name for value in values}
    waiting |= {name for name in every if name in listed and name not in shown}
    hidden = {name for name in every if name not in shown and name not in listed}
    if compiled is not None:
        numbers["compiled"] = Fraction(compiled)
    else:
        (waiting if compiled_listed else hidden).add("compiled")
    return Submitted(number, numbers, frozenset(waiting), frozenset(hidden), texts, colours, passed)


def grading_seen(
    number: int,
    own: Mapping[str, Fraction],
    every: Collection[str],
    listed: Collection[str],
    compiled_listed: bool,
) -> Submitted:
    waiting = {name for name in every if name in listed}
    hidden = {name for name in every if name not in listed}
    (waiting if compiled_listed else hidden).add("compiled")
    return Submitted(number, dict(own), frozenset(waiting), frozenset(hidden))


def headers_of(
    key: str,
    leaderboard: Leaderboard,
    bounds: Mapping[tuple[str, str], Bounds],
    reported: Mapping[tuple[str, str], tuple[tuple[str, str], ...]],
) -> tuple[Header, ...]:
    found: list[Header] = []
    for name, decimals in leaderboard.display:
        held = bounds.get((key, name))
        least, most = held if held is not None else (None, None)
        found.append(Header(name, decimals, least, most, reported.get((key, name), ())))
    return tuple(found)


def read_leaderboards(
    leaderboards: Mapping[str, Leaderboard],
    checked: LeaderboardsCheck,
    wanted: Sequence[str],
    rows: Sequence[Row],
    viewer: Viewer,
    *,
    released: Collection[str],
    headers: Mapping[str, tuple[Header, ...]],
    frozen_from: datetime | None = None,
    own_only: bool = False,
) -> tuple[LeaderboardView, ...]:
    """A leaderboard the viewer does not see is left out. The leaderboards a
    wanted one reads are read first, so what each serves the viewer bounds
    the columns reading it. With `own_only` each gives the viewer's own row
    alone, at its place among them all."""
    tasks, others = _what_columns_read(checked)
    served: dict[str, frozenset[WorkspaceOwner]] = {}
    found: dict[str, LeaderboardView] = {}
    for key in _leaderboard_order(checked):
        leaderboard = leaderboards[key]
        if not sees(leaderboard, viewer):
            served[key] = frozenset()
            continue
        read = _Read(key, leaderboard, viewer, tasks, others, served, released)
        found[key], given = read.read(rows, headers.get(key, ()), frozen_from, own_only)
        served[key] = frozenset(row.owner for row in given)
    return tuple(found[key] for key in wanted if key in found)


class _Read:
    def __init__(
        self,
        key: str,
        leaderboard: Leaderboard,
        viewer: Viewer,
        tasks: Mapping[ColumnRef, frozenset[str]],
        others: Mapping[ColumnRef, frozenset[str]],
        served: Mapping[str, frozenset[WorkspaceOwner]],
        released: Collection[str],
    ) -> None:
        self.key = key
        self.leaderboard = leaderboard
        self.viewer = viewer
        self.others = others
        self.served = served
        self.released = released
        self.listed = [
            name
            for name in leaderboard.shown
            if viewer.as_organiser
            or not tasks.get((key, name))
            or any(task in released for task in tasks[(key, name)])
        ]
        self.tasks = frozenset().union(
            *(tasks.get((key, name), ()) for name in leaderboard.columns)
        )

    def hidden(self, row: Row, name: str) -> bool:
        if self.viewer.as_organiser:
            return False
        if row.cells[(self.key, name)].hidden:
            return True
        return any(
            row.owner not in self.served.get(other, frozenset())
            for other in self.others.get((self.key, name), ())
        )

    def read(
        self,
        rows: Sequence[Row],
        headers: tuple[Header, ...],
        frozen_from: datetime | None,
        own_only: bool,
    ) -> tuple[LeaderboardView, Sequence[Row]]:
        """And the rows it serves, `own_only` or not."""
        leaderboard, viewer = self.leaderboard, self.viewer
        own = leaderboard.audience.rows == "own" and not viewer.as_organiser
        candidates = [row for row in rows if not own or row.owner == viewer.own]
        keys = tuple(
            (name, way)
            for name, way in leaderboard.sort
            if name in self.listed and not any(self.hidden(row, name) for row in candidates)
        )
        dropped = tuple(
            name
            for name, way in leaderboard.sort
            if name in self.listed and (name, way) not in keys
        )
        # A place among rows not served would tell of them.
        placed = bool(leaderboard.sort) and len(keys) == len(leaderboard.sort) and not own

        def order(row: Row) -> tuple[object, ...]:
            found: list[object] = []
            for name, way in keys:
                number = row.cells[(self.key, name)].number
                if number is None:
                    found.append(UNSCORED)
                else:
                    found.append((0, -number if way == "desc" else number))
            return tuple(found)

        listed = sorted(candidates, key=lambda row: (order(row), row.name, str(row.owner)))
        kept = listed if viewer.as_organiser else self._cut(listed, order)
        places: dict[WorkspaceOwner, int | None] = {}
        last: tuple[object, ...] | None = None
        place = 0
        for index, row in enumerate(listed, start=1):
            current = order(row)
            if current != last:
                place, last = index, current
            places[row.owner] = None if _unscored(current) else place
        shown = tuple(
            self._row(row, places[row.owner] if placed else None)
            for row in kept
            if not own_only or row.owner == viewer.own
        )
        view = LeaderboardView(
            self.key,
            leaderboard.title_or(self.key),
            leaderboard.audience,
            tuple(self._header(header) for header in headers if header.name in self.listed),
            keys,
            shown,
            dropped,
            frozen_from if not viewer.as_organiser else None,
            viewer.as_organiser,
        )
        return view, kept

    def _header(self, header: Header) -> Header:
        """For anyone but organisers, naming no self-reported value of a task not
        released."""
        if self.viewer.as_organiser:
            return header
        reported = tuple(each for each in header.self_reported if each[0] in self.released)
        return replace(header, self_reported=reported)

    def _cut(self, listed: Sequence[Row], order: Callable[[Row], tuple[object, ...]]) -> list[Row]:
        """With a number, that many from the top and those tied with the last
        on the keys left, none tied when no key is left or the last has no
        number on any, and the viewer's own."""
        rows = self.leaderboard.audience.rows
        if not isinstance(rows, int):
            return list(listed)
        kept = list(listed[:rows])
        if kept and order(kept[-1]) and not _unscored(order(kept[-1])):
            last = order(kept[-1])
            kept += [row for row in listed[rows:] if order(row) == last]
        mine = next((row for row in listed if row.owner == self.viewer.own), None)
        if mine is not None and mine not in kept:
            kept.append(mine)
        return kept

    def _row(self, row: Row, place: int | None) -> LeaderboardViewRow:
        told = self.viewer.as_organiser or row.owner == self.viewer.own
        cells: list[LeaderboardCell] = []
        for name in self.listed:
            cell = row.cells[(self.key, name)]
            if self.hidden(row, name):
                # Why a cell has no number is told only where its counts
                # are, so on another row hidden, waiting and missing read
                # alike.
                cells.append(LeaderboardCell(name, None, hidden=told))
                continue
            text = None if cell.number is not None else cell.text
            outcome = (
                {"word": text, "colour": cell.colour}
                if text is not None and cell.colour is not None
                else None
            )
            cells.append(
                LeaderboardCell(
                    name,
                    cell.number,
                    _counted(cell.counted) if told else (),
                    _counted(cell.waiting) if told else (),
                    text=None if outcome is not None else text,
                    outcome=outcome,
                )
            )
        frozen = sum(count for task, count in row.frozen.items() if task in self.tasks)
        grading = sum(count for task, count in row.grading.items() if task in self.tasks)
        return LeaderboardViewRow(
            row.owner, row.name, place, tuple(cells), frozen, told, grading if told else 0
        )


def _counted(found: Collection[tuple[str, int]]) -> tuple[Counted, ...]:
    return tuple(Counted(task, number) for task, number in sorted(found))


def _what_columns_read(
    checked: LeaderboardsCheck,
) -> tuple[dict[ColumnRef, frozenset[str]], dict[ColumnRef, frozenset[str]]]:
    """The order has each column after those it reads, so one pass gathers
    both."""
    tasks: dict[ColumnRef, frozenset[str]] = {}
    others: dict[ColumnRef, frozenset[str]] = {}
    for leaderboard, name in checked.order:
        shape = checked.shapes[leaderboard][name]
        read_tasks = set(shape.tasks)
        read_leaderboards: set[str] = set()
        for other in shape.columns:
            read_tasks |= tasks.get(other, frozenset())
            read_leaderboards |= others.get(other, frozenset())
            read_leaderboards.add(other[0])
        read_leaderboards.discard(leaderboard)
        tasks[(leaderboard, name)] = frozenset(read_tasks)
        others[(leaderboard, name)] = frozenset(read_leaderboards)
    return tasks, others


def leaderboards_read(checked: LeaderboardsCheck, wanted: Collection[str]) -> list[str]:
    """`wanted` and every leaderboard a column of theirs reads, each read
    whole, since what a leaderboard serves a viewer bounds a column reading
    it."""
    found = set(wanted)
    waiting = list(wanted)
    while waiting:
        leaderboard = waiting.pop()
        for shape in checked.shapes.get(leaderboard, {}).values():
            for other, _ in shape.columns:
                if other not in found:
                    found.add(other)
                    waiting.append(other)
    return [leaderboard for leaderboard in checked.shapes if leaderboard in found]


def _leaderboard_order(checked: LeaderboardsCheck) -> list[str]:
    """Those reading each other come last in the file's order: a column
    reading a leaderboard not read yet is hidden from anyone but organisers,
    which errs towards hiding."""
    leaderboards = list(dict.fromkeys(leaderboard for leaderboard, _ in checked.order))
    reads = {
        leaderboard: {
            other
            for name in checked.shapes[leaderboard]
            for other, _ in checked.shapes[leaderboard][name].columns
            if other != leaderboard
        }
        for leaderboard in leaderboards
    }
    order: list[str] = []
    waiting = list(leaderboards)
    while waiting:
        ready = [leaderboard for leaderboard in waiting if reads[leaderboard] <= set(order)]
        if not ready:
            return order + waiting
        order += ready
        waiting = [leaderboard for leaderboard in waiting if leaderboard not in order]
    return order

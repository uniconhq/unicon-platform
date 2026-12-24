"""A regrade of many and what it changed.

Each submission's latest attempt is set beside the result that counted for
it when the regrade began. `failed` is no result yet, its latest attempt a
system error or cancelled; `over_limit` ended without being graded since
its contestant had no room left under `submissions.max`.

A changed value has no direction: up and down are a row's place on a
leaderboard, which the leaderboard's sort says.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction

from unicon.domain.ids import PublicationId
from unicon.domain.leaderboards import Counted, Header, LeaderboardView
from unicon.domain.names import WorkspaceOwner
from unicon.domain.publication_record import Publication
from unicon.domain.run_results import Worked
from unicon.domain.run_showing import value_given


class RegradeCause(StrEnum):
    REJUDGE = "rejudge"
    SAVE = "save"


class ChangeKind(StrEnum):
    REGRADED = "regraded"
    NEW = "new"
    RUNNING = "running"
    FAILED = "failed"
    OVER_LIMIT = "over_limit"


GRADED = (ChangeKind.REGRADED, ChangeKind.NEW)


@dataclass(frozen=True, slots=True)
class Compared:
    change: ChangeKind
    earlier: int | None
    now: int | None


def counted_under(
    cause: RegradeCause, against: PublicationId, publications: Sequence[Publication]
) -> PublicationId:
    """The task's latest publication just before the regrade began:
    `against` itself for a rejudge, which publishes nothing.
    """
    if cause is RegradeCause.REJUDGE:
        return against
    own = next((each for each in publications if each.id == against), None)
    before = [each for each in publications if own is not None and each.number < own.number]
    return max(before, key=lambda each: each.number).id if before else against


def change_of(earlier: int | None) -> ChangeKind:
    """Only a finished result is asked about here."""
    return ChangeKind.NEW if earlier is None else ChangeKind.REGRADED


def counted(changes: Iterable[ChangeKind]) -> dict[ChangeKind, int]:
    found = Counter(changes)
    return {change: found[change] for change in ChangeKind}


@dataclass(frozen=True, slots=True)
class ValueChange:
    name: str
    before: Fraction | None
    after: Fraction | None
    waiting: bool = False
    text_before: str | None = None
    text_after: str | None = None
    outcome_before: Mapping[str, str] | None = None
    outcome_after: Mapping[str, str] | None = None


@dataclass(frozen=True, slots=True)
class CellDiff:
    column: str
    before: Fraction | None
    after: Fraction | None
    waiting: tuple[Counted, ...] = ()
    text_before: str | None = None
    text_after: str | None = None
    outcome_before: Mapping[str, str] | None = None
    outcome_after: Mapping[str, str] | None = None

    @property
    def changed(self) -> bool:
        """A colour alone is no change."""
        said = _said(self.text_before, self.outcome_before)
        return self.before != self.after or said != _said(self.text_after, self.outcome_after)


def _said(text: str | None, outcome: Mapping[str, str] | None) -> str | None:
    return outcome["word"] if outcome is not None else text


@dataclass(frozen=True, slots=True)
class RowDiff:
    """`regrading` are submissions the regrade is still grading, whose
    result from before it the after side reads meanwhile, so the row may
    still move."""

    owner: WorkspaceOwner
    name: str
    place_before: int | None
    place_after: int | None
    cells: tuple[CellDiff, ...]
    regrading: tuple[Counted, ...] = ()


@dataclass(frozen=True, slots=True)
class LeaderboardDiff:
    """As organisers read it, every row and cell and no freeze. `unread` has no
    headers and no rows, since the publication the results counted under
    before no longer reads."""

    leaderboard: str
    title: str
    headers: tuple[Header, ...]
    sort: tuple[tuple[str, str], ...]
    rows: tuple[RowDiff, ...]
    unread: bool = False


def leaderboard_diff(
    before: LeaderboardView,
    after: LeaderboardView,
    regrading: Mapping[WorkspaceOwner, tuple[Counted, ...]],
) -> LeaderboardDiff:
    was = {row.owner: row for row in before.rows}
    rows: list[RowDiff] = []
    for row in after.rows:
        then = was.get(row.owner)
        cells = tuple(
            CellDiff(
                cell.column,
                old.number if old is not None else None,
                cell.number,
                cell.waiting,
                old.text if old is not None else None,
                cell.text,
                old.outcome if old is not None else None,
                cell.outcome,
            )
            for cell in row.cells
            for old in (then.cell(cell.column) if then is not None else None,)
        )
        rows.append(
            RowDiff(
                row.owner,
                row.name,
                then.place if then is not None else None,
                row.place,
                cells,
                regrading.get(row.owner, ()),
            )
        )
    return LeaderboardDiff(after.key, after.title, after.headers, after.sort, tuple(rows))


def run_changes(
    before: Worked | None,
    after: Worked,
    colours_before: Mapping[str, Mapping[str, str]],
    colours_after: Mapping[str, Mapping[str, str]],
) -> tuple[ValueChange, ...]:
    """A value giving an outcome column's word is told as its outcome, in
    the colours of the publication each side counted under; a colour alone
    is no change."""
    then = before.outcomes if before is not None else {}
    values: list[ValueChange] = []
    for name in [*after.outcomes, *(each for each in then if each not in after.outcomes)]:
        was, now = then.get(name), after.outcomes.get(name)
        old = was.number if was is not None else None
        new = now.number if now is not None else None
        old_text = was.text if was is not None else None
        new_text = now.text if now is not None else None
        waits = now is not None and now.waiting
        if old != new or old_text != new_text or (was is not None and was.waiting) != waits:
            old_look = value_given(name, old_text, colours_before)
            new_look = value_given(name, new_text, colours_after)
            values.append(
                ValueChange(
                    name,
                    old,
                    new,
                    waits,
                    old_look.get("text"),
                    new_look.get("text"),
                    old_look.get("outcome"),
                    new_look.get("outcome"),
                )
            )
    return tuple(values)

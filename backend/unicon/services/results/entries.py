"""The marks managers enter for a submission's `entered` values.

Each entry is one `entries` row, never changed or deleted, so who changed a
mark stays known. A regrade never touches an entry: a mark is the
submission's, not its grading's. A mark reaches a contestant only once a
leaderboard cell shown to them counted the submission, so it never tells which
submission a hidden cell chose; entering one nudges nobody for the same reason.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Final

from sqlalchemy import or_, select

from unicon.db.tables import Entry
from unicon.domain.blocks.catalogue import ENTERED
from unicon.domain.blocks.evaluate import blocks_in
from unicon.domain.blocks.numbers import exact, written
from unicon.domain.definitions import TaskDefinition
from unicon.domain.errors import InvalidMark, MarkChanged, NotFound
from unicon.domain.ids import TaskId, VersionId
from unicon.domain.names import WorkspaceOwner
from unicon.domain.roles import Role, contest_id_of, task_scope
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import grading
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view

log = get_logger(__name__)

MOST_MARK_CHARACTERS: Final = 40
"""The longest mark's text, sign, digits and point together."""


@dataclass(frozen=True, slots=True)
class Entered:
    """One mark entered for a submission's value; `mark` is none when cleared."""

    value: str
    mark: str | None
    by: int
    at: datetime


@action
async def enter(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    owner: WorkspaceOwner,
    number: int,
    value: str,
    mark: str | None,
    *,
    seen: str | None,
) -> Entered:
    """None or "" clears the mark: the entry is still kept, with who and
    when. `InvalidMark` for a value the live publication gives no `entered`
    block, or a mark that is not a number within its bounds. `MarkChanged`
    when the mark is no longer `seen`, the one the organiser was shown, unless
    it is already the one sent.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    settings = await contestant_view.contest(ctx, contest_id_of(task_scope(task)))
    current = await contestant_view.task(ctx, task, settings)
    if current is None:
        raise NotFound(grading.NO_SUCH_SUBMISSION)
    bounds = entered_bounds(current.definition).get(value)
    if bounds is None:
        raise InvalidMark(
            f"{value} takes no entered mark: the task's live version gives it no entered block."
        )
    number_of = None
    if mark is None or mark == "":
        kept: str | None = None
    else:
        number_of = _mark(mark)
        least, most = bounds
        if number_of is None or not least <= number_of <= most:
            raise InvalidMark(
                f"Enter a number from {written(least)} to {written(most)} for {value}, such as "
                f"{written(least)}."
            )
        kept = _stored(mark)
    workspace = ctx.adapters.workspaces.workspace_of(contest_id_of(task_scope(task)), owner)
    submission = await grading.submission_at(ctx, workspace, task, number)
    await ctx.db.refresh(submission, ["id"], with_for_update={"key_share": True})
    held = (await entered_of(ctx, task, submission.id)).get(value)
    if held not in (number_of, _plain(seen or "")):
        now = None if held is None else written(held)
        raise MarkChanged(
            f"Someone {'cleared' if now is None else 'set'} the mark for {value}"
            f"{'' if now is None else f' to {now}'} after you opened this page. "
            "Look at it, then enter yours again if it should still change.",
            mark=now,
        )
    entered = Entered(value, kept, organiser.user.id, ctx.now)
    ctx.db.add(
        Entry(
            task_id=task,
            submission_id=submission.id,
            value=value,
            mark=entered.mark,
            entered_by=entered.by,
            entered_at=entered.at,
        )
    )
    await ctx.db.flush()
    log.info(
        "entries.entered",
        task=task,
        number=number,
        value=value,
        user_id=organiser.user.id,
    )
    return entered


async def entered_of(ctx: Context, task: TaskId, submission: str) -> dict[str, Fraction]:
    """The latest mark for each of the submission's values, by `entries.seq`;
    a value with none is left out.
    """
    return (await entered_for(ctx, task, [submission]))[submission]


MOST_NAMED = 100
"""For more submissions every mark of the task is read, as naming thousands in
a query takes longer."""


async def entered_for(
    ctx: Context, task: TaskId, submissions: Iterable[str]
) -> dict[str, dict[str, Fraction]]:
    wanted = sorted(set(submissions))
    found: dict[str, dict[str, Fraction]] = {submission: {} for submission in wanted}
    if not wanted:
        return found
    asked = select(Entry.submission_id, Entry.value, Entry.mark).where(Entry.task_id == task)
    if len(wanted) <= MOST_NAMED:
        asked = asked.where(or_(Entry.submission_id.in_(wanted), Entry.submission_id.is_(None)))
    for submission, value, mark in await ctx.db.execute(asked.order_by(Entry.seq)):
        if submission is not None and submission not in found:
            continue
        marks = [found[submission]] if submission is not None else list(found.values())
        if mark is None:
            # A start: the value was given its `entered` block again.
            for each in marks:
                each.pop(value, None)
            continue
        number = _plain(mark)
        if number is None:
            raise ValueError(f"An entry for {value} holds {mark!r}, which is no mark.")
        for each in marks:
            each[value] = number
    return found


async def start_again(
    ctx: Context, task: TaskId, values: Iterable[str], by: int, version: VersionId
) -> None:
    """Start each of `values` with no marks at `version`, once, so a value
    removed and added again never takes back its old marks. Written before the
    version is published, so any mark entered under it comes after.
    """
    started = await ctx.db.scalars(
        select(Entry.value).where(Entry.task_id == task, Entry.version == version)
    )
    for value in sorted(set(values) - set(started)):
        ctx.db.add(
            Entry(task_id=task, value=value, entered_by=by, entered_at=ctx.now, version=version)
        )
    await ctx.db.flush()


def entered_bounds(definition: TaskDefinition | None) -> dict[str, tuple[Fraction, Fraction]]:
    """Each value a manager enters a mark for, in the task's order, with the least
    and the most it may be."""
    bounds: dict[str, tuple[Fraction, Fraction]] = {}
    for name, tree in definition.scoring.values.items() if definition is not None else ():
        for block in blocks_in(tree, ENTERED)[:1]:
            least, most = exact(block["at_least"]), exact(block["at_most"])
            assert least is not None and most is not None, "the save checks the bounds"
            bounds[name] = (least, most)
    return bounds


def _mark(text: str) -> Fraction | None:
    """A plain decimal such as `7` or `-2.5`, or none for anything else:
    an exponent, a word, too long.
    """
    if len(text) > MOST_MARK_CHARACTERS:
        return None
    return _plain(text)


def _plain(text: str) -> Fraction | None:
    if not text or any(each not in "+-.0123456789" for each in text):
        return None
    try:
        return exact(Decimal(text))
    except InvalidOperation:
        return None


def _stored(text: str) -> str:
    """The same number with no sign but a minus and no trailing zeros; at
    most one character longer than what was entered.
    """
    number = Decimal(text)
    if number == 0:
        return "0"
    kept = format(number, "f")
    return kept.rstrip("0").rstrip(".") if "." in kept else kept

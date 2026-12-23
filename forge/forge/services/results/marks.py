"""The submissions an entrant marks, which a leaderboard reads as each
submission's `marked`. Marks change until the entrant's close on the task, their
extension included, and are frozen after it. Marking grades nothing.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select

from forge.db.tables import Mark, Submission
from forge.domain import release as rules
from forge.domain.definitions import ContestDefinition
from forge.domain.errors import MarkLimit, MarksFrozen, MarksOff, NotApproved
from forge.domain.ids import TaskId, WorkspaceId
from forge.domain.leaderboard_task_check import marks_of
from forge.domain.registration import Status
from forge.domain.release import close_of
from forge.domain.roles import contest_id_of, task_scope
from forge.domain.sessions import Session
from forge.log import get_logger
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import grading, locks, release
from forge.services.entrants import submitters
from forge.services.entrants.submitters import Person
from forge.services.release import SeenTask

log = get_logger(__name__)

NOT_MARKED = (
    "This task does not take marks: no leaderboard reads which of its submissions an entrant marks."
)


@dataclass(frozen=True, slots=True)
class Marks:
    task: TaskId
    numbers: tuple[int, ...]
    most: int
    closes_at: datetime
    frozen: bool


@action
async def held(ctx: Context, seen: SeenTask) -> Marks:
    person = await submitters.person(ctx, seen)
    workspace, most, closes_at = _place(person)
    return await _marks(ctx, person, workspace, most, closes_at)


@action
async def mark(ctx: Context, session: Session, task: TaskId, number: int) -> Marks:
    person = await _under_rules(ctx, session, task)
    workspace, most, closes_at = _place(person)
    await _change(ctx, person, workspace, closes_at)
    submission = await grading.submission_at(ctx, workspace, task, number)
    marked = await numbers_of(ctx, workspace, task)
    if number not in marked:
        if len(marked) >= most:
            raise MarkLimit(
                f"You have marked {most} {'submission' if most == 1 else 'submissions'} on this "
                "task, the most you can. Unmark one first.",
                limit=most,
            )
        ctx.db.add(Mark(submission_id=submission.id, marked_by=person.session.user_id))
        await ctx.db.flush()
        log.info("marks.marked", task=task, workspace=workspace, number=number)
    return await _marks(ctx, person, workspace, most, closes_at)


@action
async def unmark(ctx: Context, session: Session, task: TaskId, number: int) -> Marks:
    person = await _under_rules(ctx, session, task)
    workspace, most, closes_at = _place(person)
    await _change(ctx, person, workspace, closes_at)
    await ctx.db.execute(
        delete(Mark).where(
            Mark.submission_id.in_(
                select(Submission.id).where(
                    Submission.workspace_id == workspace,
                    Submission.task_id == task,
                    Submission.number == number,
                )
            )
        )
    )
    log.info("marks.unmarked", task=task, workspace=workspace, number=number)
    return await _marks(ctx, person, workspace, most, closes_at)


async def numbers_of(ctx: Context, workspace: WorkspaceId, task: TaskId) -> set[int]:
    return set(
        (
            await ctx.db.scalars(
                select(Submission.number)
                .join(Mark, Mark.submission_id == Submission.id)
                .where(Submission.workspace_id == workspace, Submission.task_id == task)
            )
        ).all()
    )


async def marked_at(ctx: Context, tasks: Collection[TaskId]) -> frozenset[str]:
    """The id of every submission to `tasks` its entrant marked."""
    return frozenset(
        await ctx.db.scalars(
            select(Mark.submission_id)
            .join(Submission, Submission.id == Mark.submission_id)
            .where(Submission.task_id.in_(sorted(tasks)))
        )
    )


async def most_held(ctx: Context, task: TaskId) -> tuple[int, int]:
    """And how many entrants hold that many; `(0, 0)` when none holds any."""
    counts = (
        await ctx.db.execute(
            select(func.count())
            .select_from(Mark)
            .join(Submission, Submission.id == Mark.submission_id)
            .where(Submission.task_id == task)
            .group_by(Submission.workspace_id)
        )
    ).scalars()
    held = sorted(counts, reverse=True)
    if not held:
        return 0, 0
    return held[0], held.count(held[0])


def _place(person: Person) -> tuple[WorkspaceId, int, datetime]:
    row = person.entrant
    if row is None or row.status != Status.APPROVED or person.workspace is None:
        raise NotApproved("Only approved entrants can mark submissions.")
    settings: ContestDefinition = person.settings
    entry = settings.entry(person.published.name)
    most = marks_of(settings, entry) if entry is not None else None
    if entry is None or most is None:
        raise MarksOff(NOT_MARKED)
    extension = submitters.extension(person)
    return person.workspace, most, close_of(settings, entry, extension)


async def _under_rules(ctx: Context, session: Session, task: TaskId) -> Person:
    """The contest's rules are held before the task's `marks` and the
    entrant's close are read, so a save lowering a task's marks counts every
    mark already made.
    """
    await locks.hold_rules(ctx, contest_id_of(task_scope(task)), shared=True)
    return await submitters.person(ctx, await release.seen_task(ctx, session, task, rules.released))


async def _change(
    ctx: Context, person: Person, workspace: WorkspaceId, closes_at: datetime
) -> None:
    """Marks of one entrant on one task change one after another, under a lock
    held until the unit of work ends, so an entrant never holds more than they may.
    """
    if ctx.now >= closes_at:
        raise MarksFrozen("This task has closed for you, so your marks can no longer change.")
    await locks.hold(ctx, locks.Lock.MARKS, f"{workspace}|{person.task}")
    await submitters.hold_standing(ctx, person)


async def _marks(
    ctx: Context, person: Person, workspace: WorkspaceId, most: int, closes_at: datetime
) -> Marks:
    numbers = await numbers_of(ctx, workspace, person.task)
    return Marks(person.task, tuple(sorted(numbers)), most, closes_at, ctx.now >= closes_at)

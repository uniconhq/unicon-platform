"""The queue of submissions whose `entered` values wait for a mark from a manager."""

from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from sqlalchemy import select

from unicon.db.tables import Submission
from unicon.domain.errors import NotFound
from unicon.domain.ids import TaskId
from unicon.domain.leaderboard_task_check import leaderboards_of
from unicon.domain.leaderboards import ORGANISER, alone, counted_in
from unicon.domain.names import WorkspaceOwner
from unicon.domain.release import close_of
from unicon.domain.roles import Role, contest_id_of, contest_scope, holds, task_scope
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view, timelines
from unicon.services.results import leaderboards
from unicon.services.results.entries import entered_bounds, entered_for


@dataclass(frozen=True, slots=True)
class QueuedMark:
    """A submission's mark for one `entered` value, none while missing, and
    the least and the most it may be."""

    value: str
    mark: Fraction | None
    at_least: Fraction
    at_most: Fraction


@dataclass(frozen=True, slots=True)
class Queued:
    """A submission a contestant's cells counted, with each `entered` value's mark."""

    number: int
    counted_by: tuple[tuple[str, str], ...]
    marks: tuple[QueuedMark, ...]


@dataclass(frozen=True, slots=True)
class QueuedContestant:
    """One contestant in the grading queue, their submissions oldest first."""

    owner: WorkspaceOwner
    name: str
    closed_at: datetime
    submissions: tuple[Queued, ...]


@action
async def queue(ctx: Context, organiser: Organiser, task: TaskId) -> tuple[QueuedContestant, ...]:
    """Each contestant the task has closed for, with the submissions a cell of
    any leaderboard counted, as organisers read them. A caller with no role at
    the contest is listed only the cells reading this task alone, since which
    submission a cell reading another task counted can tell of that task's
    values.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    contest = contest_id_of(task_scope(task))
    settings = await contestant_view.contest(ctx, contest)
    current = await contestant_view.task(ctx, task, settings)
    if current is None:
        raise NotFound(contestant_view.NO_SUCH_TASK)
    entry = current.entry
    found = await leaderboards.read(ctx, contest, settings, list(settings.leaderboards), ORGANISER)
    cells = None
    if not holds(organiser.grants, contest_scope(contest), Role.OBSERVER):
        cells = alone(leaderboards_of(settings), current.name)
    counted = counted_in(found, current.name, cells)
    if entry is None or not counted:
        return ()
    names = {row.owner: row.name for leaderboard in found for row in leaderboard.rows}
    extensions = await timelines.of_owners(ctx, list(counted))
    closed = {owner: close_of(settings, entry, extensions[owner]) for owner in counted}
    rows = sorted(
        (owner for owner in counted if ctx.now >= closed[owner]),
        key=lambda owner: (names.get(owner, ""), str(owner)),
    )
    workspaces = {ctx.adapters.workspaces.workspace_of(contest, owner): owner for owner in rows}
    ids: dict[tuple[WorkspaceOwner, int], str] = {}
    if workspaces:
        for workspace, number, submission in await ctx.db.execute(
            select(Submission.workspace_id, Submission.number, Submission.id).where(
                Submission.task_id == task, Submission.workspace_id.in_(sorted(workspaces))
            )
        ):
            ids[(workspaces[workspace], number)] = submission
    marks = await entered_for(ctx, task, ids.values())
    bounds = entered_bounds(current.definition)

    def queued(owner: WorkspaceOwner, number: int, by: tuple[tuple[str, str], ...]) -> Queued:
        held = marks.get(ids.get((owner, number), ""), {})
        return Queued(
            number,
            by,
            tuple(QueuedMark(value, held.get(value), *bounds[value]) for value in bounds),
        )

    return tuple(
        QueuedContestant(
            owner,
            names.get(owner, ""),
            closed[owner],
            tuple(queued(owner, number, by) for number, by in sorted(counted[owner].items())),
        )
        for owner in rows
    )

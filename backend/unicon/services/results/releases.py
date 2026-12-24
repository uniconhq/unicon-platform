"""A manager releasing a task's results, and taking a release back.

Each action is a `releases` row, never changed or deleted, and the latest row
is the task's state. A grading already made keeps the split it was made with,
so neither action grades anything again.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import select

from unicon.db.tables import Release
from unicon.db.tables.releases import HIDDEN_AGAIN, RELEASED
from unicon.domain.errors import ConfirmationRequired, NotFound
from unicon.domain.ids import TaskId
from unicon.domain.live import Nudge, NudgeKind
from unicon.domain.roles import Role, contest_id_of, task_scope
from unicon.domain.run_task import listed_words
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import contestants, locks
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view
from unicon.services.publications.contestant_view import PublishedTask
from unicon.services.release import task_shown

log = get_logger(__name__)

TAKE_BACK_WARNING: Final = (
    "Contestants may already have seen these results; hiding them again won't undo that."
)
NO_PUBLICATION: Final = "The task has no publication yet. Save it so that it publishes."


@dataclass(frozen=True, slots=True)
class ResultsAction:
    """`by_name` is none when Forgejo does not say."""

    action: str
    by: int
    by_name: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class ResultsState:
    released: bool
    history: tuple[ResultsAction, ...]


async def state_of(ctx: Context, task: TaskId) -> ResultsState:
    """Each organiser's username is asked of Forgejo, so this is never
    called under the task's hold.
    """
    rows = (
        (await ctx.db.execute(select(Release).where(Release.task_id == task).order_by(Release.seq)))
        .scalars()
        .all()
    )
    names: dict[int, str | None] = {}
    for row in rows:
        if row.acted_by not in names:
            names[row.acted_by] = await contestants.username_of(ctx, row.acted_by) or None
    history = tuple(
        ResultsAction(row.action, row.acted_by, names[row.acted_by], row.acted_at) for row in rows
    )
    return ResultsState(bool(history) and history[-1].action == RELEASED, history)


@action
async def state(ctx: Context, organiser: Organiser, task: TaskId) -> ResultsState:
    require(organiser, task_scope(task), Role.OBSERVER)
    return await state_of(ctx, task)


@action
async def release(
    ctx: Context, organiser: Organiser, task: TaskId, *, confirmed: bool = False
) -> bool:
    """Whether a row was added; `state` reads the outcome once committed."""
    return await _act(ctx, organiser, task, RELEASED, confirmed=confirmed)


@action
async def hide_again(
    ctx: Context, organiser: Organiser, task: TaskId, *, confirmed: bool = False
) -> bool:
    """From now on the task works as if it had never been released.
    Whether a row was added; `state` reads the outcome once committed.
    """
    return await _act(ctx, organiser, task, HIDDEN_AGAIN, confirmed=confirmed)


async def _act(
    ctx: Context, organiser: Organiser, task: TaskId, act: str, *, confirmed: bool
) -> bool:
    """Forgejo is asked before the task is held alone, as a save holds
    it, so a submit or a regrade in flight never waits on Forgejo.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    found = await contestant_view.task(ctx, task)
    if found is None:
        raise NotFound(NO_PUBLICATION)
    contest = contest_id_of(task_scope(task))
    heard = await task_shown(ctx, contest, task)
    await locks.hold_task(ctx, task)
    if await contestant_view.results_released(ctx, task) == (act == RELEASED):
        return False
    if not confirmed:
        if act == RELEASED:
            raise ConfirmationRequired(_release_words(found), action="release")
        raise ConfirmationRequired(TAKE_BACK_WARNING, action="hide_again")
    ctx.db.add(Release(task_id=task, action=act, acted_by=organiser.user.id, acted_at=ctx.now))
    await ctx.db.flush()
    ctx.nudge(
        Nudge(NudgeKind.RESULTS, task, scope=task_scope(task), contest=contest if heard else None)
    )
    log.info("results.acted", task=task, action=act, by=organiser.user.id)
    return True


def _release_words(found: PublishedTask) -> str:
    scoring = found.definition.scoring
    listed = listed_words(scoring.show.after_release)
    if not listed:
        shows = "Its scoring's show lists nothing under after_release, so nothing more is shown."
    else:
        shows = (
            f"Every contestant of {found.name} will be shown, from now on, what its scoring's show "
            f"lists under after_release: {', '.join(listed)}."
        )
    return (
        f"{shows} You can hide the results again later, though contestants may have seen them "
        "by then."
    )

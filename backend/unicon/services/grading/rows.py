"""The gradings' rows: finding and locking them, what a row's status and its
submission's attempts say, and telling the pages that show one that it moved.
"""

import uuid
from collections.abc import Iterable, Sequence
from datetime import timedelta

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import selectinload

from unicon.db.tables import Grading, Submission
from unicon.db.tables.gradings import SAVE, SCORE
from unicon.domain.errors import NotFound
from unicon.domain.grading import UNFINISHED, GradingStatus
from unicon.domain.ids import OrgId, TaskId, WorkspaceId
from unicon.domain.live import Nudge, NudgeKind
from unicon.domain.publication_record import Publication
from unicon.domain.roles import task_scope
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services.grading.records import NO_SUCH_GRADING, NO_SUCH_SUBMISSION

PUBLICATION_KEPT = timedelta(hours=1)
"""A publication never changes, so the time only bounds what is held."""


async def find(ctx: Context, grading: uuid.UUID, *, lock: bool = False) -> Grading | None:
    query = select(Grading).where(Grading.id == grading)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await ctx.db.execute(query)).scalar_one_or_none()


@action
async def task_of(ctx: Context, grading: uuid.UUID) -> TaskId:
    """The scope the route's guard checks an organiser at before a control
    that names only the grading."""
    row = await find(ctx, grading)
    if row is None:
        raise NotFound(NO_SUCH_GRADING)
    return row.task_id


async def submissions_of(
    ctx: Context, *where: ColumnElement[bool], lock: bool = False, results: bool = True
) -> Sequence[Submission]:
    """The submissions `where` picks, by workspace and number, each with all
    its `gradings` as they stand. With `lock` those are held first, always in
    one order, so two callers never wait on each other in a circle. Without
    `results` no grading's `result` is read, which for every run of a whole
    task's submissions may be gigabytes.
    """
    if lock:
        await ctx.db.execute(
            select(Grading.id)
            .where(Grading.submission_id.in_(select(Submission.id).where(*where)))
            .order_by(Grading.submission_id, Grading.attempt)
            .with_for_update()
        )
    gradings = selectinload(Submission.gradings)
    found = await ctx.db.scalars(
        select(Submission)
        .where(*where)
        .order_by(Submission.workspace_id, Submission.task_id, Submission.number)
        .options(
            gradings.immediateload(Grading.submission),
            *([] if results else [gradings.defer(Grading.result)]),
        )
        .execution_options(populate_existing=True)
    )
    return found.all()


async def submission_at(
    ctx: Context, workspace: WorkspaceId, task: TaskId, number: int
) -> Submission:
    """The workspace's submission `number` to the task; `NotFound` for none."""
    found = await ctx.db.scalar(
        select(Submission).where(
            Submission.workspace_id == workspace,
            Submission.task_id == task,
            Submission.number == number,
        )
    )
    if found is None:
        raise NotFound(NO_SUCH_SUBMISSION)
    return found


async def publication_of(ctx: Context, row: Grading) -> Publication:
    """`NotFound` when the task no longer has it, which is not kept."""
    task, publication = row.task_id, row.publication_id

    async def read() -> Publication:
        for found in await ctx.adapters.workspaces.list_publications(task):
            if found.id == publication:
                return found
        raise NotFound(f"{task} has no publication {publication}")

    return await ctx.memo.remembered(
        f"gradings.publication.{task}.{publication}", PUBLICATION_KEPT, read
    )


def org_of(row: Grading) -> OrgId:
    return OrgId(task_scope(row.task_id).org)


def unfinished(row: Grading) -> bool:
    return row.status in UNFINISHED


def has_result(row: Grading) -> bool:
    """Whether an attempt finished with a result its submission may count,
    which one that is `done` always has (`Ending`)."""
    return row.status == GradingStatus.DONE


def latest_with_result(attempts: Iterable[Grading]) -> Grading | None:
    """The attempt the submission counts, or none while none has a result."""
    return max(
        (other for other in attempts if has_result(other)),
        key=lambda other: other.attempt,
        default=None,
    )


def previous_with_result(attempts: Iterable[Grading], row: Grading) -> Grading | None:
    return latest_with_result(other for other in attempts if other.attempt < row.attempt)


def cancelled_by_manager(row: Grading) -> bool:
    """Whether a manager cancelled the submission. While it is the latest attempt
    this is final: nothing grades it again, and unless an earlier attempt
    finished with a result, it is left out of what `submissions.max` counts.
    """
    return row.status == GradingStatus.CANCELLED and row.cancel_reason is not None


def finish(ctx: Context, row: Grading, status: GradingStatus, *, error: str | None = None) -> None:
    """The row alone. What follows an end is `ending`'s."""
    row.status = status
    row.finished_at = ctx.now
    row.error = error
    changed(ctx, row)
    if row.pipeline == SAVE:
        ctx.nudge(Nudge(NudgeKind.CHECKS, row.publication_id, scope=task_scope(row.task_id)))


def changed(ctx: Context, row: Grading) -> None:
    """Nudge whoever may hear of the grading that it moved, once the unit of
    work commits; every write of a grading's status calls this. A score row
    nudges no one, since the grading it scores is nudged once it ends.
    """
    if row.pipeline == SCORE:
        return
    owner = (
        None
        if row.pipeline == SAVE
        else ctx.adapters.workspaces.owner_of(row.submission.workspace_id)
    )
    ctx.nudge(
        Nudge(
            NudgeKind.GRADING,
            str(row.id),
            contestant=str(owner.contestant_id) if owner is not None else None,
            scope=task_scope(row.task_id),
        )
    )

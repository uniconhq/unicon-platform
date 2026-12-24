"""Storing a submission from what Forgejo holds of it, and finding those that
are not stored.

A submit names its submission at Forgejo first and stores it after, so one
cut off in between is at Forgejo alone. Its version's note says who sent it,
when, with what key and from which uploads, so whoever finds it stores it as
its own submit would have: the contestant's next submit, or the operator's
`unicon reconcile` after a restore.

One stored and not at Forgejo, as when the copy of Forgejo restored is the
older one, keeps its row and its results, and its files are gone.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product

from sqlalchemy import select, update

from unicon.db.tables import Submission, Upload
from unicon.domain.errors import NotFound, PortError
from unicon.domain.ids import PublicationId, TaskId, WorkspaceId
from unicon.domain.submissions import Submitted
from unicon.domain.uploads import UploadStatus
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import contestants, grading, locks, names
from unicon.services.publications import contestant_view
from unicon.services.submissions.reading import forgejo_failure

log = get_logger(__name__)


async def listed(ctx: Context, workspace: WorkspaceId, task: TaskId) -> tuple[Submitted, ...]:
    """Those Forgejo holds; none while the place to submit is not made."""
    try:
        return await ctx.adapters.workspaces.list_submissions(workspace, task)
    except NotFound:
        return ()
    except PortError as exc:
        raise forgejo_failure(exc, "submissions.list_failed", task=task) from None


async def store(
    ctx: Context,
    task: TaskId,
    workspace: WorkspaceId,
    publication: PublicationId,
    made: Submitted,
) -> Submission:
    """The submission's row, its first grading, and its uploads used up. The
    grading takes the released split while the task's results are released."""
    row = Submission(
        id=made.id,
        task_id=task,
        workspace_id=workspace,
        number=made.number,
        version=made.version,
        submitted_at=made.note.arrived,
        submitted_by=made.note.by,
        idempotency_key=made.note.key,
    )
    grading.add_grading(
        ctx,
        task=task,
        publication=publication,
        submission=row,
        released_split=await contestant_view.results_released(ctx, task),
    )
    await ctx.db.flush()
    await ctx.db.execute(
        update(Upload)
        .where(Upload.id.in_(made.note.uploads))
        .values(status=UploadStatus.CONSUMED, submission_id=row.id)
    )
    return row


@dataclass(frozen=True, slots=True)
class Recovered:
    """`clashing` are those not stored, since another submission is stored
    under their number."""

    stored: int = 0
    clashing: tuple[Submitted, ...] = ()


async def recover(
    ctx: Context, task: TaskId, workspace: WorkspaceId, made: Sequence[Submitted]
) -> Recovered:
    """Store each of `made` that is not stored. The caller holds the
    workspace's submits, and listed `made` under that hold.

    A submit's try that lands after its resend leaves a second version with
    the same key, which is the same submission. `NotFound` when one is to be
    stored and the task has nothing live to grade it against.
    """
    rows = await ctx.db.execute(
        select(Submission.idempotency_key, Submission.number).where(
            Submission.workspace_id == workspace, Submission.task_id == task
        )
    )
    stored = dict(rows.all())
    taken = set(stored.values())
    lost: dict[str, Submitted] = {}
    clashing: list[Submitted] = []
    for each in made:
        if each.note.key in stored:
            continue
        if each.number in taken:
            clashing.append(each)
        else:
            lost.setdefault(each.note.key, each)
    if clashing:
        numbers = [each.number for each in clashing]
        log.warning("submissions.clashing", task=task, workspace=workspace, numbers=numbers)
    if not lost:
        return Recovered(clashing=tuple(clashing))
    live = await contestant_view.live(ctx, task)
    if not live:
        raise NotFound(f"{task} has no live publication")
    for each in lost.values():
        await store(ctx, task, workspace, live[-1].id, each)
        log.info("submissions.recovered", task=task, workspace=workspace, number=each.number)
    return Recovered(len(lost), tuple(clashing))


@dataclass(frozen=True, slots=True)
class Reconciled:
    """`unread` names each place to submit that could not be read, or whose
    submissions could not be stored, so was left as it was. `clashing` names
    each submission left at Forgejo alone, since another is stored under its
    number."""

    contests: int
    submissions: int
    inserted: int
    unread: tuple[str, ...] = ()
    clashing: tuple[str, ...] = ()


async def reconcile(ctx: Context) -> Reconciled:
    """Recover the submissions of every contest's every task that the
    database names: with an empty one, it finds nothing to go through. A place
    that fails is left for the next run, and the rest are gone through still."""
    contests = seen = inserted = 0
    unread: list[str] = []
    clashing: list[str] = []
    for contest, tasks in (await names.tasks_by_contest(ctx)).items():
        contests += 1
        workspaces = await contestants.workspaces_of(ctx, contest)
        for task, workspace in product(tasks, workspaces):
            try:
                found, recovered = await _reconcile_place(ctx, task, workspace)
            except PortError as exc:
                await ctx.db.rollback()
                place = f"{task} of {workspace}"
                log.warning("reconcile.place_unread", place=place, error=type(exc).__name__)
                unread.append(place)
                continue
            seen += found
            inserted += recovered.stored
            clashing += [
                f"submission {each.number} to {task} of {workspace}" for each in recovered.clashing
            ]
    log.info(
        "reconcile.done",
        contests=contests,
        submissions=seen,
        inserted=inserted,
        unread=unread,
        clashing=clashing,
    )
    return Reconciled(contests, seen, inserted, tuple(unread), tuple(clashing))


async def _reconcile_place(
    ctx: Context, task: TaskId, workspace: WorkspaceId
) -> tuple[int, Recovered]:
    """How many submissions the place holds, and those stored now. Committed
    at once, so a save or a submit waits for one place only."""
    await locks.hold_task(ctx, task, shared=True)
    await locks.hold_submits(ctx, workspace, task)
    made = await listed(ctx, workspace, task)
    recovered = await recover(ctx, task, workspace, made)
    await ctx.db.commit()
    return len(made), recovered

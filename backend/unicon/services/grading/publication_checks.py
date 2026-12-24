"""A task's save rows: queueing one, and where each publication's check stands.

A publication whose plan holds steps done at the save is checked by a `save`
row of its own before it goes live; until then contestants keep being graded on
the one before. The row's end makes it live (`ending`).
"""

from collections.abc import Collection, Sequence
from dataclasses import replace

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on

from unicon.db.tables import Grading, StepOutput
from unicon.db.tables.gradings import SAVE
from unicon.domain.grading import UNFINISHED, GradingStatus
from unicon.domain.ids import PublicationId, TaskId
from unicon.domain.primitives import code_of
from unicon.domain.publication_record import (
    Check,
    FailedProgram,
    Publication,
    failed_checks,
)
from unicon.domain.run_plan import RunPlan
from unicon.domain.run_plan.records import COMPILE_ERROR
from unicon.domain.run_plan.values import TaskFile, WorkflowFile, each_written
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services.grading.attempts import add_grading, stop
from unicon.services.publications import contestant_view

log = get_logger(__name__)


async def queue_save(
    ctx: Context, task: TaskId, publication: PublicationId, plan: RunPlan, by: int | None
) -> Grading | None:
    """Every unfinished save row of the task is cancelled first, since a
    later save replaces what it checked. Called under the task's hold.
    """
    checking = (
        await ctx.db.scalars(
            select(Grading)
            .where(
                Grading.task_id == task,
                Grading.pipeline == SAVE,
                Grading.status.in_(UNFINISHED),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    for row in checking:
        await stop(ctx, row)
    if not plan.pipeline("save"):
        return None
    attempts = await ctx.db.scalar(
        select(func.max(Grading.attempt)).where(
            Grading.pipeline == SAVE, Grading.publication_id == publication
        )
    )
    return add_grading(
        ctx,
        task=task,
        publication=publication,
        attempt=(attempts or 0) + 1,
        saved_by=by,
        pipeline=SAVE,
    )


async def checks(ctx: Context, task: TaskId, made: Sequence[Publication]) -> dict[str, Check]:
    """Where each publication not live stands, by its id. One checked first
    with no row is `unchecked`, its save having failed after it was made.
    """
    rows = (
        (
            await ctx.db.execute(
                select(Grading)
                .where(Grading.task_id == task, Grading.pipeline == SAVE)
                .order_by(Grading.publication_id, Grading.attempt.desc())
                .ext(distinct_on(Grading.publication_id))
            )
        )
        .scalars()
        .all()
    )
    found: dict[str, Check] = {each.id: "unchecked" for each in made if each.checked_first}
    for row in rows:
        check = _check_of(row)
        if check is None:
            found.pop(row.publication_id, None)
        else:
            found[row.publication_id] = check
    return found


async def failed(
    ctx: Context, task: TaskId, refused: Collection[Publication]
) -> dict[str, Publication]:
    """Each publication in `refused` with what refused it, from its latest
    save row; one whose row graded nothing is left out."""
    if not refused:
        return {}
    given = {each.id: each for each in refused}
    rows = (
        (
            await ctx.db.execute(
                select(Grading)
                .where(
                    Grading.task_id == task,
                    Grading.pipeline == SAVE,
                    Grading.publication_id.in_(sorted(given)),
                )
                .order_by(Grading.publication_id, Grading.attempt.desc())
                .ext(distinct_on(Grading.publication_id))
            )
        )
        .scalars()
        .all()
    )
    found: dict[str, Publication] = {}
    for row in rows:
        publication = given[row.publication_id]
        plan = await contestant_view.plan_at(ctx, task, publication.version)
        colours = {
            name: entry.outcomes
            for name, entry in plan.reports.items()
            if entry.outcomes is not None
        }
        found[row.publication_id] = replace(
            publication,
            failed_checks=failed_checks(row.result, colours),
            failed_programs=await _failed_programs(ctx, row, plan),
        )
    return found


async def _failed_programs(ctx: Context, row: Grading, plan: RunPlan) -> tuple[FailedProgram, ...]:
    """Each of `row`'s builds that did not compile."""
    once = (row.result or {}).get("once") or {}
    broken = [step for step, word in (once.get("steps") or {}).items() if word == COMPILE_ERROR]
    if not broken:
        return ()
    built = await ctx.db.scalars(
        select(StepOutput)
        .where(StepOutput.grading_id == row.id, StepOutput.step.in_(broken))
        .order_by(StepOutput.step)
    )
    return tuple(
        FailedProgram(
            name=each.step.removeprefix("build-"),
            files=tuple(
                written.path
                for written in each_written([code_of(plan.steps[each.step].inputs or {})])
                if isinstance(written, TaskFile | WorkflowFile)
            ),
            log=str(each.outputs.get("log") or ""),
        )
        for each in built
    )


async def check_again(
    ctx: Context, task: TaskId, publication: PublicationId, plan: RunPlan, by: int | None
) -> Check | None:
    """A save of the same files as `publication` checks it again when its
    checking was refused, replaced or `unchecked` (no row, since the save
    that made it failed after publishing). Called under the task's hold.
    """
    latest = await ctx.db.scalar(
        select(Grading)
        .where(Grading.pipeline == SAVE, Grading.publication_id == publication)
        .order_by(Grading.attempt.desc())
        .limit(1)
    )
    if latest is None:
        check: Check | None = "unchecked" if plan.pipeline("save") else None
    else:
        check = _check_of(latest)
    if check in ("refused", "replaced", "unchecked"):
        await queue_save(ctx, task, publication, plan, by)
        log.info("gradings.publication_checked_again", task=task, publication=publication)
        return "checking"
    return check


async def checking(ctx: Context, publication: PublicationId) -> bool:
    """Whether a save row still checks `publication`, as `checks` reports it."""
    latest = await ctx.db.scalar(
        select(Grading)
        .where(Grading.pipeline == SAVE, Grading.publication_id == publication)
        .order_by(Grading.attempt.desc())
        .limit(1)
    )
    return latest is not None and _check_of(latest) == "checking"


def _check_of(row: Grading) -> Check | None:
    """None once live. A failed row's retry is made as it ends, so the latest
    row of a publication that still says `system_error` has none to come."""
    if row.live_at is not None:
        return None
    status = row.status
    if status in UNFINISHED:
        return "checking"
    return "replaced" if status is GradingStatus.CANCELLED else "refused"

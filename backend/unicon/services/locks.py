"""The locks actions take at Postgres so that no two of them change one thing at
once. Each is held until the unit of work that took it ends, and several are
taken in the order `services/grading/__init__.py` gives.
"""

from enum import IntEnum

from sqlalchemy import text

from unicon.domain.ids import ContestId, TaskId, WorkspaceId
from unicon.runtime.context import Context


class Lock(IntEnum):
    """The first key: what is locked. The second is which one, hashed by Postgres."""

    ROLES = 0x524F4C45
    RULES = 0x52554C45
    TASK = 0x5441534B
    NEW_TASKS = 0x4E544153
    SUBMITS = 0x5355424D
    PLACES = 0x504C4143
    PEOPLE = 0x50504C45
    MARKS = 0x4D41524B
    POSTS = 0x414E5357
    UPLOADS = 0x55504C44
    PART_UPLOADS = 0x50415254
    ORG_PROFILE = 0x4F524750


async def hold(ctx: Context, lock: Lock, which: str, *, shared: bool = False) -> None:
    """Written as text, since a `select()` counts as a read, and after only
    reads `ctx.let_go` ends the transaction, and the lock with it.
    """
    take = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    await ctx.db.execute(
        text(f"SELECT {take}(:lock, hashtext(:which))"), {"lock": int(lock), "which": which}
    )


async def hold_rules(ctx: Context, contest: ContestId, *, shared: bool = False) -> None:
    """Held alone by a save of the settings or of a task, so the checks each
    makes against the other read what the other left; shared by a change to
    a contestant's marks, so a count of marks is not passed by a mark in flight.
    """
    await hold(ctx, Lock.RULES, contest, shared=shared)


async def hold_task(ctx: Context, task: TaskId, *, shared: bool = False) -> None:
    """Held alone by a save, the end of its check, a rejudge and a manager's
    retry, each of which may change what the task grades against or number new
    attempts of many submissions; shared by a submit and by the end of one
    submission's grading, which add to that submission alone. So each starts
    from every attempt the others made, and a submit lands on the publication
    a save leaves. Taken before any lock on a grading's row.
    """
    await hold(ctx, Lock.TASK, task, shared=shared)


async def hold_task_now(ctx: Context, task: TaskId) -> bool:
    """`hold_task`, shared, or false at once while another holds it alone or
    waits to."""
    taken = await ctx.db.scalar(
        text("SELECT pg_try_advisory_xact_lock_shared(:lock, hashtext(:which))"),
        {"lock": int(Lock.TASK), "which": task},
    )
    return bool(taken)


async def hold_submits(ctx: Context, workspace: WorkspaceId, task: TaskId) -> None:
    """Whatever may take one of a workspace's places under the task's
    `submissions.max` happens one after another: its submits, their recovery
    and the retry of one that failed. So the places are counted once for each
    and no submission is stored twice. The task is held first (`hold_task`).
    """
    await hold(ctx, Lock.SUBMITS, f"{workspace}|{task}")

"""Taking a task out of its contest, by a manager of the contest: removed
while nobody has submitted to it, withdrawn (hidden from contestants, kept for
organisers, and able to be put back) once anyone has.

The request names the one the organiser confirmed, and is refused when that
changed since, so a removal never loses a submission.
"""

from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import delete, func, select, update

from unicon.db.tables import Contestant, Name, Submission, Upload
from unicon.db.tables import Invite as InviteRow
from unicon.domain.content import File
from unicon.domain.contest_entries import NoEntry, with_withdrawn, without_entry
from unicon.domain.definitions import CONTEST_FILE, parse_contest
from unicon.domain.errors import (
    Conflict,
    NotFound,
    PortError,
    TakeOutChanged,
    TakeOutRefused,
)
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.invites import InviteStatus
from unicon.domain.leaderboard_task_check import leaderboards_of
from unicon.domain.names import ContestantOwner, Named
from unicon.domain.roles import Role, contest_id_of, contest_scope, task_scope
from unicon.domain.yaml_models import InvalidDefinition
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import locks, making, names
from unicon.services.access import Organiser, require
from unicon.services.contestants import places
from unicon.services.publications import contestant_view, timelines
from unicon.services.results import leaderboards

log = get_logger(__name__)


class TakeOut(StrEnum):
    """`remove` while nobody has submitted to the task, `withdraw` once anyone has."""

    REMOVE = "remove"
    WITHDRAW = "withdraw"


def take_out_of(submissions: int) -> TakeOut:
    return TakeOut.REMOVE if submissions == 0 else TakeOut.WITHDRAW


@dataclass(frozen=True, slots=True)
class UnlistedTask:
    """A task of the contest that its settings do not list."""

    task: Named
    submissions: int


@dataclass(frozen=True, slots=True)
class PutBack:
    """What each leaderboard reports of its tasks now, as a save reports it."""

    notes: tuple[str, ...]


async def submission_counts(ctx: Context, tasks: list[TaskId]) -> dict[TaskId, int]:
    """Any contestant's submissions, whatever became of them; a task with none
    is left out.
    """
    if not tasks:
        return {}
    rows = await ctx.db.execute(
        select(Submission.task_id, func.count())
        .where(Submission.task_id.in_(tasks))
        .group_by(Submission.task_id)
    )
    return dict(rows.all())


@action
async def unlisted(
    ctx: Context, organiser: Organiser, contest: ContestId
) -> tuple[UnlistedTask, ...]:
    """What a removal that stopped halfway leaves, or an entry deleted by
    hand; `take_out` removes one with no submissions. Needs the manager role
    at the contest.
    """
    require(organiser, contest_scope(contest), Role.MANAGER)
    settings = parse_contest((await _settings_file(ctx, contest)).content)
    entries = {entry.id for entry in settings.tasks}
    left = [task for task in await names.tasks_of(ctx, contest) if task.name not in entries]
    counts = await submission_counts(ctx, [TaskId(task.id) for task in left])
    return tuple(UnlistedTask(task, counts.get(TaskId(task.id), 0)) for task in left)


@action
async def take_out(ctx: Context, organiser: Organiser, task: TaskId, confirmed: TakeOut) -> TakeOut:
    """`TakeOutChanged` when it would now do the other; `TakeOutRefused`
    when a leaderboard reads a task to be removed, the settings do not list
    one to be withdrawn, or it holds a submission with no row. The count and
    the deletion are made with the task held as a save holds it, so no
    submission lands in between.
    """
    contest = contest_id_of(task_scope(task))
    require(organiser, contest_scope(contest), Role.MANAGER)
    name = await _name(ctx, task)
    await locks.hold_rules(ctx, contest)
    await locks.hold_task(ctx, task)
    count = (await submission_counts(ctx, [task])).get(task, 0)
    would = take_out_of(count)
    if would is not confirmed:
        raise TakeOutChanged(_changed(name, count, would), submissions=count, take_out=would.value)
    found = await _settings_file(ctx, contest)
    if would is TakeOut.WITHDRAW:
        await _withdraw(ctx, contest, found, name, organiser.user.id)
        log.info("tasks.withdrawn", task=task, user_id=organiser.user.id)
        return would
    await _remove(ctx, contest, found, task, name, organiser.user.id)
    log.info("tasks.removed", task=task, user_id=organiser.user.id)
    return would


@action
async def put_back(ctx: Context, organiser: Organiser, task: TaskId) -> PutBack:
    """Checked as a save of the contest's settings taking `withdrawn` out
    of its entry would be.
    """
    contest = contest_id_of(task_scope(task))
    require(organiser, contest_scope(contest), Role.MANAGER)
    name = await _name(ctx, task)
    await locks.hold_rules(ctx, contest)
    found = await _settings_file(ctx, contest)
    updated = _marked(found, name, False)
    if updated is None:
        return PutBack(())
    before, after = parse_contest(found.content), parse_contest(updated)
    timeline = await timelines.check_contest(ctx, contest, before, after)
    problems = list(timeline.problems)
    checked = await leaderboards.check_contest(ctx, contest, before, after)
    problems += checked.problems
    if problems:
        raise InvalidDefinition(CONTEST_FILE, problems)
    await _write(ctx, contest, found, updated, f"Put {name} back in the contest", organiser.user.id)
    places.ahead_at(ctx, task)
    log.info("tasks.put_back", task=task, user_id=organiser.user.id)
    return PutBack(tuple(checked.notes))


async def _name(ctx: Context, task: TaskId) -> str:
    found = (await names.names_of(ctx, [task])).get(task)
    if found is None:
        raise NotFound(names.NO_SUCH_TASK)
    return found


def _changed(name: str, count: int, would: TakeOut) -> str:
    if would is TakeOut.WITHDRAW:
        said = f"{count} submission" + ("s" if count != 1 else "")
        return (
            f"{name} has {said} now, so it can no longer be removed, only withdrawn: hidden "
            "from contestants and counted on no leaderboard, its submissions kept."
        )
    return f"Nobody has submitted to {name}, so it would be removed, not withdrawn."


async def _settings_file(ctx: Context, contest: ContestId) -> File:
    """`InvalidDefinition` when the settings do not read."""
    try:
        found = await ctx.adapters.content.read_file(PLATFORM, contest, CONTEST_FILE)
    except NotFound as exc:
        raise NotFound(names.NO_SUCH_CONTEST) from exc
    parse_contest(found.content)
    return found


def _marked(found: File, name: str, withdrawn: bool) -> bytes | None:
    try:
        return with_withdrawn(found.content, name, withdrawn)
    except NoEntry:
        raise TakeOutRefused(
            f"The contest's settings do not list {name} among their tasks. Add it there first."
        ) from None


async def _write(
    ctx: Context, contest: ContestId, found: File, updated: bytes, message: str, author: int
) -> None:
    """Written by the platform, with the manager who asked as the author."""
    await ctx.adapters.content.write_file(
        PLATFORM,
        contest,
        CONTEST_FILE,
        updated,
        message=message,
        expected=found.token,
        author=author,
    )
    contestant_view.forget_contests(ctx)
    places.forget_tasks(ctx, contest)


async def _withdraw(ctx: Context, contest: ContestId, found: File, name: str, author: int) -> None:
    updated = _marked(found, name, True)
    if updated is not None:
        await _write(ctx, contest, found, updated, f"Withdraw {name} from the contest", author)


async def _remove(
    ctx: Context, contest: ContestId, found: File, task: TaskId, name: str, author: int
) -> None:
    """The step that cannot be taken back goes last; what was done before
    a step that fails is put back, as `create` undoes a try. A leaderboard
    reading the task refuses it: taking it out is the organisers' call.
    """
    settings = parse_contest(found.content)
    keys = leaderboards_of(settings).reading(name)
    naming = [
        leaderboard.title_or(key)
        for key, leaderboard in settings.leaderboards.items()
        if key in keys
    ]
    if naming:
        raise TakeOutRefused(
            f"The leaderboard {naming[0]} reads the results of {name}. Take {name} out of that "
            "leaderboard's columns first, then remove the task.",
            leaderboards=naming,
        )
    made = making.undo_on_rollback(ctx, "tasks", task=task)
    try:
        updated = without_entry(found.content, name)
        if updated is not None:
            await _write(ctx, contest, found, updated, f"Remove {name} from the contest", author)
            made.add("contest_entry", contest, _restore(ctx, contest, found, updated, author))
        await _forget(ctx, contest, task, name)
        await _drop_places(ctx, contest, task, name)
        await ctx.adapters.content.delete_place(task)
    except PortError as exc:
        raise making.failure(exc, "tasks.remove_failed", task=task) from None


async def _drop_places(ctx: Context, contest: ContestId, task: TaskId, name: str) -> None:
    """A place holding a submission the platform has no row for, which a
    crash or a restore can leave, refuses the removal, so it never loses one.
    """
    rows = await ctx.db.scalars(select(Contestant.id).where(Contestant.contest_id == contest))
    for contestant in rows.all():
        workspace = ctx.adapters.workspaces.workspace_of(contest, ContestantOwner(contestant))
        try:
            await ctx.adapters.workspaces.delete_submission_place(workspace, task)
        except Conflict:
            raise TakeOutRefused(
                f"{name} holds a submission Unicon has no record of, so it cannot be removed. "
                "Withdraw it instead, and tell whoever runs Unicon."
            ) from None
    await ctx.db.execute(delete(Upload).where(Upload.task_id == task))


def _restore(
    ctx: Context, contest: ContestId, found: File, updated: bytes, author: int
) -> making.Removal:
    """Put the entry back only while the file still says what the removal wrote."""

    async def restore() -> None:
        now = await ctx.adapters.content.read_file(PLATFORM, contest, CONTEST_FILE)
        if now.content != updated:
            raise Conflict(f"{CONTEST_FILE} changed after the task was taken out")
        await ctx.adapters.content.write_file(
            PLATFORM,
            contest,
            CONTEST_FILE,
            found.content,
            message="Put the removed task back",
            expected=now.token,
            author=author,
        )
        contestant_view.forget_contests(ctx)

    return restore


async def _forget(ctx: Context, contest: ContestId, task: TaskId, name: str) -> None:
    """Drop what the platform keeps that names the task, so its name may be
    taken again.
    """
    await ctx.db.execute(delete(Name).where(Name.id == task))
    rows = await ctx.db.scalars(select(Contestant).where(Contestant.contest_id == contest))
    for row in rows:
        if row.extension_tasks is not None and name in row.extension_tasks:
            row.extension_tasks = [each for each in row.extension_tasks if each != name]
    await ctx.db.execute(
        update(InviteRow)
        .where(InviteRow.scope == task_scope(task).path, InviteRow.status == InviteStatus.PENDING)
        .values(status=InviteStatus.WITHDRAWN, decided_at=ctx.now)
    )
    await ctx.db.flush()

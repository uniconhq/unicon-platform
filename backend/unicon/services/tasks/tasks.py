"""Making a task, listing a contest's tasks, and where its files stand
against its publications.

A step of `create` that fails fails the request, and what the try already made
is removed again, best effort, before the person is told.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from unicon.domain.blocks.leaderboard_shape_check import alike_problem, name_in_formula
from unicon.domain.ci_files.task_file import TaskFacts, build_task
from unicon.domain.contest_entries import with_entry
from unicon.domain.definitions import (
    CONTEST_FILE,
    STATEMENT_FILE,
    ContestDefinition,
    ContestTask,
    letters,
    parse_contest,
    starter_task,
    title_of,
)
from unicon.domain.environment import TASK_SET
from unicon.domain.environment.tools import language_name, tool_words
from unicon.domain.errors import Conflict, NotFound, PortError
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId, VersionId
from unicon.domain.leaderboard_task_check import marks_of
from unicon.domain.names import Named, validate_contest_or_task_name
from unicon.domain.publication_record import Publication
from unicon.domain.release import NONE, due_of
from unicon.domain.roles import Role, contest_id_of, contest_scope, holds, task_scope
from unicon.domain.yaml_models import InvalidDefinition, Problem
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import locks, making, may, names
from unicon.services.access import Organiser, observed_in, require
from unicon.services.grading import publication_checks
from unicon.services.may import PlaceMay
from unicon.services.publications import contestant_view, task_files
from unicon.services.publications.planning import PlannedTask
from unicon.services.results import releases
from unicon.services.results.releases import ResultsState
from unicon.services.tasks import save as task_save
from unicon.services.tasks import withdrawing
from unicon.services.tasks.withdrawing import TakeOut

log = get_logger(__name__)

LIST_TRIES = 3


@dataclass(frozen=True, slots=True)
class Toolchain:
    """`tool` is the one picked with its version, `gcc 14.3.0`; `version` is
    the one the task named, none for the newest."""

    name: str
    tool: str
    version: str | None


@dataclass(frozen=True, slots=True)
class TaskState:
    """A draft is a head no publication froze; one with no errors was held
    back, or not saved since it was made. `statement_written` is false for a
    blank statement or the starter's placeholder, and when nothing is published.
    """

    head: VersionId
    latest: Publication | None
    draft: bool
    errors: tuple[Problem, ...]
    statement_written: bool
    head_statement_written: bool
    results: ResultsState
    may: PlaceMay
    toolchains: dict[str, Toolchain] = field(default_factory=dict)
    missing: tuple[Missing, ...] = ()


@dataclass(frozen=True, slots=True)
class Missing:
    """`statement`, or the top key of `task.yaml` its save is refused at,
    `task` for the file as a whole, with the first problem there.
    """

    part: str
    text: str


STATEMENT_UNWRITTEN = "The statement is not written yet."


def missing_of(written: bool, errors: Sequence[Problem]) -> tuple[Missing, ...]:
    """Its statement first, then each part a problem is at, in the save's order."""
    found = [] if written else [Missing("statement", STATEMENT_UNWRITTEN)]
    seen: set[str] = set()
    for problem in errors:
        part = str(problem["path"][0]) if problem["path"] else "task"
        if part not in seen:
            seen.add(part)
            found.append(Missing(part, problem["message"]))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class Timeline:
    """Each time at its default where the entry gives none."""

    release_at: datetime
    due: datetime | None
    closes: datetime


@dataclass(frozen=True, slots=True)
class TaskStanding:
    """One task of a contest as its organisers work from it. Taking it out is
    none while it is withdrawn; marks are none while no leaderboard reads
    the ones marked.
    """

    task: Named
    label: str
    state: TaskState
    timeline: Timeline
    withdrawn: bool = False
    submissions: int = 0
    take_out: TakeOut | None = None
    marks: int | None = None


@action
async def create(
    ctx: Context, organiser: Organiser, contest: ContestId, name: str, *, title: str | None = None
) -> Named:
    """Needs the manager role at the contest. `Conflict` when the name is
    taken, or a formula would read it as another task's."""
    parent = contest_scope(contest)
    require(organiser, parent, Role.MANAGER)
    validate_contest_or_task_name(name)
    if not await ctx.adapters.content.exists(contest):
        raise NotFound(f"There is no contest {(await names.labelled(ctx, parent)).name}.")
    for other in await names.tasks_of(ctx, contest):
        if other.name != name and name_in_formula(other.name) == name_in_formula(name):
            raise Conflict(alike_problem(name, other.name, "task"))
    task = await names.reserve_task(ctx, contest, name)
    made = making.undo_on_rollback(ctx, "tasks", task=task)
    try:
        await making.place(
            made,
            "task",
            task,
            ctx.adapters.content.create_task(
                contest, str(task_scope(task).task), _starter(title_of(title, name))
            ),
            lambda: ctx.adapters.content.delete_place(task),
        )
        await ctx.adapters.content.secure(task)
        await _list_in_contest(ctx, task, name, made, organiser.user.id)
    except PortError as exc:
        raise making.failure(exc, "tasks.step_failed", task=task) from None
    log.info("tasks.created", task=task, user_id=organiser.user.id)
    return Named(task, name)


def _starter(title: str) -> dict[str, bytes]:
    request, files = starter_task(title)
    built = build_task(request, TaskFacts())
    return {**files, **{path: content for path, content in built.items() if content is not None}}


async def _list_in_contest(
    ctx: Context, task: TaskId, name: str, made: making.Made, author: int
) -> None:
    """The entry is taken out again only while the file still says exactly
    what this wrote, so an organiser's change since is never undone. Tasks
    made at once add themselves one after another, under a lock of their own:
    `locks.hold_rules` is held by a whole save of a large task. A change to
    the settings meanwhile has the file read again.
    """
    contest = contest_id_of(task_scope(task))
    await locks.hold(ctx, locks.Lock.NEW_TASKS, contest)
    for tried in range(1, LIST_TRIES + 1):
        found = await ctx.adapters.content.read_file(PLATFORM, contest, CONTEST_FILE)
        try:
            updated = with_entry(found.content, name)
        except InvalidDefinition as exc:
            log.warning("tasks.not_listed", task=task, reason=str(exc))
            return
        if updated is None:
            return
        try:
            await ctx.adapters.content.write_file(
                PLATFORM,
                contest,
                CONTEST_FILE,
                updated,
                message=f"Add {name} to the contest's tasks",
                expected=found.token,
                author=author,
            )
        except Conflict:
            if tried == LIST_TRIES:
                raise
            continue
        break

    async def unlist() -> None:
        now = await ctx.adapters.content.read_file(PLATFORM, contest, CONTEST_FILE)
        if now.content != updated:
            raise Conflict(f"{CONTEST_FILE} changed after the task was added")
        await ctx.adapters.content.write_file(
            PLATFORM,
            contest,
            CONTEST_FILE,
            found.content,
            message=f"Take {name} out of the contest's tasks",
            expected=now.token,
            author=author,
        )

    made.add("contest_entry", contest, unlist)
    log.info("tasks.listed", task=task)


@action
async def state(ctx: Context, organiser: Organiser, task: TaskId) -> TaskState:
    """A head that is not what the latest publication froze is checked the
    way a save checks it, so the errors are always the current ones. Needs
    the observer role at the task.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    head = await ctx.adapters.content.list_files(organiser.identity, task)
    made = await ctx.adapters.workspaces.list_publications(task)
    latest = made[-1] if made else None
    if latest is not None:
        latest = replace(
            latest, check=(await publication_checks.checks(ctx, task, made)).get(latest.id)
        )
        refused = [latest] if latest.check == "refused" else []
        latest = (await publication_checks.failed(ctx, task, refused)).get(latest.id, latest)
    token = head.tokens.get(STATEMENT_FILE)
    written = token is not None and await contestant_view.statement_written_at(
        ctx, task, head.version, token
    )
    results_now = await releases.state_of(ctx, task)
    locked = (
        (await task_files.read_at(ctx, task, latest.version)).lock if latest is not None else None
    )
    toolchains = {
        language: Toolchain(
            language_name(language),
            tool_words(language, entry.picked),
            str(entry.asked["version"]) if "version" in entry.asked else None,
        )
        for language, entry in (locked.sets[TASK_SET]["linux-64"] if locked else {}).items()
    }
    allowed = may.at_place(organiser.grants, task_scope(task))
    if latest is not None and latest.version == head.version:
        return TaskState(
            head.version,
            latest,
            False,
            (),
            written,
            written,
            results_now,
            allowed,
            toolchains,
            missing_of(written, ()),
        )
    checked = await task_save.check_head(ctx, organiser.identity, task, head, made)
    errors = () if isinstance(checked, PlannedTask) else tuple(checked)
    published_written = latest is not None and await contestant_view.statement_written_at(
        ctx, task, latest.version, latest.id
    )
    return TaskState(
        head.version,
        latest,
        True,
        errors,
        published_written,
        written,
        results_now,
        allowed,
        toolchains,
        missing_of(written, errors),
    )


@action
async def list_publications(
    ctx: Context, organiser: Organiser, task: TaskId
) -> tuple[Publication, ...]:
    """Oldest first, each one not live with where it stands, and each
    refused with the checks and programs that failed it. Needs the observer role at the task.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    made = await ctx.adapters.workspaces.list_publications(task)
    found = await publication_checks.checks(ctx, task, made)
    checked = [replace(each, check=found.get(each.id)) for each in made]
    failed = await publication_checks.failed(
        ctx, task, [each for each in checked if each.check == "refused"]
    )
    return tuple(failed.get(each.id, each) for each in checked)


@action
async def standing(
    ctx: Context, organiser: Organiser, contest: ContestId
) -> tuple[TaskStanding, ...]:
    """Every task the contest lists that the organiser holds a role at.
    `InvalidDefinition` naming `contest.yaml` when its settings do not read.
    Each task costs Forgejo what `state` does.
    """
    observed = observed_in(organiser, contest)
    if observed is not None and not observed:
        return ()
    settings = await _settings(ctx, contest)
    ids = await names.task_ids(ctx, contest, [entry.id for entry in settings.tasks])
    counts = await withdrawing.submission_counts(ctx, [*ids.values()])
    await ctx.let_go()
    found: list[TaskStanding] = []
    for index, entry in enumerate(settings.tasks):
        task = ids.get(entry.id)
        if task is None or (observed is not None and task not in observed):
            continue
        where = await state(ctx, organiser, task)
        count = counts.get(task, 0)
        found.append(
            TaskStanding(
                task=Named(task, entry.id),
                label=letters(index),
                state=where,
                timeline=_timeline(settings, entry),
                withdrawn=entry.withdrawn,
                submissions=count,
                take_out=None if entry.withdrawn else withdrawing.take_out_of(count),
                marks=marks_of(settings, entry),
            )
        )
    return tuple(found)


async def _settings(ctx: Context, contest: ContestId) -> ContestDefinition:
    """`InvalidDefinition` with every problem when they do not read, for
    the organisers who mend them.
    """
    try:
        found = await ctx.adapters.content.read_file(PLATFORM, contest, CONTEST_FILE)
    except NotFound as exc:
        raise NotFound(names.NO_SUCH_CONTEST) from exc
    return parse_contest(found.content)


def _timeline(settings: ContestDefinition, entry: ContestTask) -> Timeline:
    return Timeline(
        release_at=settings.release_of(entry),
        due=due_of(entry, NONE),
        closes=settings.closes_of(entry),
    )


@dataclass(frozen=True, slots=True)
class ListedTask:
    """A task in its contest's list."""

    id: str
    name: str
    may_manage: bool


@action
async def list_tasks(
    ctx: Context, organiser: Organiser, contest: ContestId
) -> tuple[ListedTask, ...]:
    """For an observer of the contest, the ones Forgejo lets them read."""
    observed = observed_in(organiser, contest)
    listed = (
        await ctx.adapters.content.list_tasks(organiser.identity, contest)
        if observed is None
        else sorted(observed)
    )
    found = await names.named(ctx, listed)
    return tuple(
        ListedTask(
            task.id, task.name, holds(organiser.grants, task_scope(TaskId(task.id)), Role.MANAGER)
        )
        for task in found
    )

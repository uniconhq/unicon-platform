"""What a signed-in person reads of the contests they may see: the list of
them, a contest's home and a task's page, read from the git host as the platform
with the contest's visibility and the release rules applied first.

The list starts from every published contest as this process read it at most
half a minute ago, shared by everyone; a home and a task's page are read live.
Each lets go of its connection to the database before it reads the git host. A task
or contest the person may not see is the same answer as one that is not there.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from unicon.db.tables import Contestant
from unicon.domain import release as rules
from unicon.domain import run_showing
from unicon.domain.definitions import ContestDefinition, ContestVisibility, State, Submissions
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.leaderboard_task_check import marks_of
from unicon.domain.leaderboards import LeaderboardView
from unicon.domain.names import ContestantOwner, ScopeNames
from unicon.domain.registration import Status
from unicon.domain.release import Closed, Extension, close_of, due_of
from unicon.domain.roles import Role, contest_scope, holds, task_scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import Field
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import contestants, invites, names, release
from unicon.services.contestants import Mine
from unicon.services.publications import contestant_view, timelines
from unicon.services.publications.contestant_view import PublicFile, PublishedTask, ShownInput
from unicon.services.release import SeenContest, SeenTask, TaskRelease
from unicon.services.results import leaderboards


@dataclass(frozen=True, slots=True)
class ContestSummary:
    """A contest in the list."""

    contest: ContestId
    where: ScopeNames
    name: str
    start: datetime
    end: datetime
    visibility: ContestVisibility
    status: Status | None


@dataclass(frozen=True, slots=True)
class TaskEntry:
    """A task released to the person, as the contest's home lists it."""

    task: TaskId
    name: str
    label: str
    title: str
    release: TaskRelease
    due: datetime | None
    closes: datetime | None


@dataclass(frozen=True, slots=True)
class ContestHome:
    """`organises` keeps them from entering it; `now` is the server's clock,
    so a countdown agrees with it. `standing` is the contestant's own row on
    each leaderboard they read, as it shows it to them, so the home shows no
    number a leaderboard holds back.
    """

    contest: ContestId
    where: ScopeNames
    name: str
    description: str
    start: datetime
    end: datetime
    state: State
    registration: Mine
    organises: bool
    now: datetime
    tasks: tuple[TaskEntry, ...]
    standing: tuple[LeaderboardView, ...] = ()


@dataclass(frozen=True, slots=True)
class TaskPage:
    """A task as a person reads it, and nothing else of what the task holds.
    Marks are none unless the entry gives `marks` or a leaderboard reads the
    task's `marked`. `runs` and `shown_inputs` are what `show` shows at a
    moment that has come.
    """

    task: TaskId
    name: str
    label: str
    title: str
    statement: str
    submissions: Submissions
    inputs: tuple[Field, ...]
    release: TaskRelease
    due: datetime | None
    closes: datetime | None
    marks: int | None = None
    runs: tuple[Mapping[str, Any], ...] = ()
    shown_inputs: Mapping[str, Any] = field(default_factory=dict)


@action
async def contests(ctx: Context, session: Session) -> tuple[ContestSummary, ...]:
    """Organisers find their own contests from their orgs, so this lists
    what a contestant sees.
    """
    statuses = await contestants.statuses(ctx, session.user_id)
    invited = await invites.accepted_places(ctx, session.user_id)
    await ctx.let_go()
    found = []
    every = await contestant_view.every_contest_kept(ctx)
    where = await names.places_named(ctx, [contest for contest, _ in every])
    for contest, settings in every:
        status = statuses.get(contest)
        if contest in where and rules.contest_visible_to(
            settings,
            has_session=True,
            approved=status is Status.APPROVED,
            waiting=status is Status.PENDING,
            invited=status is None and contest in invited,
            is_organiser=False,
        ):
            found.append(
                ContestSummary(
                    contest=contest,
                    where=where[contest],
                    name=settings.name,
                    start=settings.start,
                    end=settings.end,
                    visibility=settings.visibility,
                    status=status,
                )
            )
    return tuple(found)


@action
async def home(ctx: Context, seen: SeenContest) -> ContestHome:
    """No task for someone waiting for approval in a hidden contest."""
    contest, settings, person = seen.contest, seen.settings, seen.person
    extension = release.contestant_extension(person)
    standing: tuple[LeaderboardView, ...] = ()
    if person.contestant is not None and _approved(person.contestant):
        owner = ContestantOwner(person.contestant.id)
        standing = await leaderboards.own_rows(ctx, contest, settings, owner)
    await ctx.let_go()
    now = ctx.now
    tasks = tuple(
        TaskEntry(
            task=task.id,
            name=task.name,
            label=task.label or task.name,
            title=task.definition.name,
            release=_to(person, release.of(settings, task.name, now, extension)),
            due=_due(task, extension),
            closes=_closes(settings, task, extension),
        )
        for task in await release.tasks_shown(ctx, seen)
    )
    panel = await contestants.panel(ctx, seen.session, contest, settings, person)
    return ContestHome(
        contest=contest,
        where=await names.scope_names(ctx, contest_scope(contest)),
        name=settings.name,
        description=settings.description or "",
        start=settings.start,
        end=settings.end,
        state=settings.state,
        registration=panel,
        organises=person.organises,
        now=now,
        tasks=tasks,
        standing=standing,
    )


@action
async def task(ctx: Context, seen: SeenTask) -> TaskPage:
    settings, person, found = seen.settings, seen.person, seen.published
    extension = release.contestant_extension(person)
    now = ctx.now
    form = await contestant_view.form(ctx, found)
    shown = await contestant_view.task_inputs(
        ctx, found, revealed=await timelines.revealed(ctx, settings, found)
    )
    return TaskPage(
        task=seen.task,
        name=found.name,
        label=found.label or found.name,
        title=found.definition.name,
        statement=await contestant_view.statement(ctx, found),
        submissions=found.definition.submissions,
        inputs=form.fields,
        release=_to(person, release.of(settings, found.name, now, extension)),
        due=_due(found, extension),
        closes=_closes(settings, found, extension),
        marks=(
            marks_of(settings, found.entry)
            if found.entry is not None and _approved(person.contestant)
            else None
        ),
        runs=shown.runs,
        shown_inputs=shown.inputs,
    )


@action
async def shown_input(
    ctx: Context,
    session: Session,
    task: TaskId,
    name: str,
    group: str | None = None,
    place: int | None = None,
    path: str | None = None,
    *,
    listing: bool = False,
) -> ShownInput:
    """An input the task's page shows that is a file or a folder.
    `NotFound` for one not shown now, the same for one hidden as for one not
    there.
    """
    seen = await release.seen_task(ctx, session, task)
    found = seen.published
    shown = await contestant_view.task_inputs(
        ctx, found, revealed=await timelines.revealed(ctx, seen.settings, found)
    )
    named = run_showing.shown_file(shown.inputs, shown.runs, name, group, place)
    return await contestant_view.shown_input(ctx, found, named, path, listing=listing)


@action
async def public_file(ctx: Context, session: Session, task: TaskId, path: str) -> PublicFile:
    """A file the task shows. One who holds a role reaching the task reads
    it from the head, released or not, so a statement shows its images while
    it is being written. `PublicFileTooLarge` for one larger than a page is
    served.
    """
    path = contestant_view.public_path(path)
    if await _organises(ctx, session, task):
        return await contestant_view.head_public_file(ctx, task, path)
    seen = await release.seen_task(ctx, session, task)
    return await contestant_view.public_file(ctx, seen.published, path)


async def _organises(ctx: Context, session: Session, task: TaskId) -> bool:
    """A role there lets them read every file of the task."""
    await ctx.let_go()
    grants = await ctx.adapters.orgs.roles_of_user(session.user_id, username=session.username_now)
    return holds(grants, task_scope(task), Role.OBSERVER)


def _due(found: PublishedTask, extension: Extension) -> datetime | None:
    if found.entry is None:
        return None
    return due_of(found.entry, extension)


def _closes(
    settings: ContestDefinition, found: PublishedTask, extension: Extension
) -> datetime | None:
    if found.entry is None:
        return None
    return close_of(settings, found.entry, extension)


def _approved(row: Contestant | None) -> bool:
    return row is not None and row.status == Status.APPROVED


def _to(person: release.Reader, found: TaskRelease) -> TaskRelease:
    """`not_approved` where it is open but they are in no approved contestant
    to submit from.
    """
    if found.open and not _approved(person.contestant):
        return replace(found, open=False, closed=Closed.NOT_APPROVED)
    return found

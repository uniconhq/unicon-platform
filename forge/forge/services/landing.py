"""What a visitor with no session reads: public contests and the statements
and shown files of their released tasks, read as the platform. A contest or
task the visitor may not see is answered as one that is not there.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from forge.domain import release as rules
from forge.domain import run_showing
from forge.domain.definitions import ContestDefinition
from forge.domain.errors import NotFound
from forge.domain.ids import ContestId, TaskId
from forge.domain.names import ScopeNames
from forge.domain.roles import contest_id_of, contest_scope, task_scope
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import names
from forge.services.publications import entrant_view, timelines
from forge.services.publications.entrant_view import PublicFile, PublishedTask, ShownInput


@dataclass(frozen=True, slots=True)
class PublicTask:
    """A released task of a public contest."""

    task: TaskId
    name: str
    label: str
    title: str


@dataclass(frozen=True, slots=True)
class PublicContest:
    """A public contest and its released tasks."""

    contest: ContestId
    where: ScopeNames
    name: str
    description: str
    start: datetime
    end: datetime
    tasks: tuple[PublicTask, ...]


@dataclass(frozen=True, slots=True)
class PublicStatement:
    """A released task of a public contest with its statement, and the
    runs and shared inputs its `show` shows now.
    """

    task: PublicTask
    statement: str
    runs: tuple[Mapping[str, Any], ...] = ()
    shown_inputs: Mapping[str, Any] = field(default_factory=dict)


@action
async def contests(ctx: Context) -> tuple[PublicContest, ...]:
    """Every public contest, newest start first, without its tasks. Read from
    a list kept up to half a minute, since anyone may ask and a fresh read
    costs the git host two reads an org.
    """
    public = [pair for pair in await entrant_view.every_contest_kept(ctx) if _public(pair[1])]
    where = await names.places_named(ctx, [contest for contest, _ in public])
    return tuple(
        _contest(contest, where[contest], settings, ())
        for contest, settings in public
        if contest in where
    )


@action
async def contest(ctx: Context, contest: ContestId) -> PublicContest:
    """A public contest with its released tasks. `NotFound` for any other."""
    settings = await _public_settings(ctx, contest, entrant_view.NO_SUCH_CONTEST)
    now = ctx.now
    tasks = tuple(
        PublicTask(task.id, task.name, task.label or task.name, task.definition.name)
        for task in await entrant_view.tasks(ctx, contest, settings)
        if rules.visible(settings, task.name, now)
    )
    where = await names.scope_names(ctx, contest_scope(contest))
    return _contest(contest, where, settings, tasks)


@action
async def statement(ctx: Context, task: TaskId) -> PublicStatement:
    """`NotFound` for any task not released in a public contest."""
    contest = contest_id_of(task_scope(task))
    settings = await _public_settings(ctx, contest, entrant_view.NO_SUCH_TASK)
    found = await _released(ctx, task, settings)
    shown = await entrant_view.task_inputs(
        ctx, found, revealed=await timelines.revealed(ctx, settings, found)
    )
    return PublicStatement(
        PublicTask(found.id, found.name, found.label or found.name, found.definition.name),
        await entrant_view.statement(ctx, found),
        shown.runs,
        shown.inputs,
    )


@action
async def shown_input(
    ctx: Context,
    task: TaskId,
    name: str,
    group: str | None = None,
    place: int | None = None,
    path: str | None = None,
    *,
    listing: bool = False,
) -> ShownInput:
    """A file or folder input the task shows now, as
    `contest_home.shown_input` finds it.
    """
    contest = contest_id_of(task_scope(task))
    settings = await _public_settings(ctx, contest, entrant_view.NO_SUCH_TASK)
    found = await _released(ctx, task, settings)
    shown = await entrant_view.task_inputs(
        ctx, found, revealed=await timelines.revealed(ctx, settings, found)
    )
    named = run_showing.shown_file(shown.inputs, shown.runs, name, group, place)
    return await entrant_view.shown_input(ctx, found, named, path, listing=listing)


@action
async def public_file(ctx: Context, task: TaskId, path: str) -> PublicFile:
    """A file the task shows, as its latest publication holds it.
    `PublicFileTooLarge` for one larger than a page is served.
    """
    path = entrant_view.public_path(path)
    contest = contest_id_of(task_scope(task))
    settings = await _public_settings(ctx, contest, entrant_view.NO_SUCH_TASK)
    found = await _released(ctx, task, settings)
    return await entrant_view.public_file(ctx, found, path)


async def _released(
    ctx: Context, task: TaskId, settings: ContestDefinition | None = None
) -> PublishedTask:
    """The task at its latest publication, once released in a public
    contest; `NotFound` otherwise.
    """
    if settings is None:
        settings = await _public_settings(
            ctx, contest_id_of(task_scope(task)), entrant_view.NO_SUCH_TASK
        )
    found = await entrant_view.task(ctx, task, settings)
    if found is None or not rules.visible(settings, found.name, ctx.now):
        raise NotFound(entrant_view.NO_SUCH_TASK)
    return found


def _public(settings: ContestDefinition) -> bool:
    return rules.contest_visible_to(settings, has_session=False, approved=False, is_organiser=False)


async def _public_settings(ctx: Context, contest: ContestId, missing: str) -> ContestDefinition:
    try:
        settings = await entrant_view.contest(ctx, contest)
    except NotFound as exc:
        raise NotFound(missing) from exc
    if not _public(settings):
        raise NotFound(missing)
    return settings


def _contest(
    contest: ContestId,
    where: ScopeNames,
    settings: ContestDefinition,
    tasks: tuple[PublicTask, ...],
) -> PublicContest:
    return PublicContest(
        contest=contest,
        where=where,
        name=settings.name,
        description=settings.description or "",
        start=settings.start,
        end=settings.end,
        tasks=tasks,
    )

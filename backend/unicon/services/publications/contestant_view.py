"""What contestants and visitors are shown of a contest and its tasks: the
contest's settings as they stand, and each task as its live publication
froze it, since a later draft is the organisers' alone. Everything is read as
the platform, so the visibility and release rules are applied here.
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial

from sqlalchemy import func, select

from unicon.db.tables import Grading, Release
from unicon.db.tables.gradings import SAVE
from unicon.db.tables.releases import RELEASED
from unicon.domain import run_showing
from unicon.domain.blocks.check import column_given
from unicon.domain.blocks.evaluate import Column
from unicon.domain.checks import check_only
from unicon.domain.content import check_path
from unicon.domain.definitions import (
    CONTEST_FILE,
    PUBLIC_FOLDER,
    STATEMENT_FILE,
    ContestDefinition,
    ContestTask,
    TaskDefinition,
    parse_contest,
    statement_written,
)
from unicon.domain.errors import InvalidPath, NotFound, PortError, PublicFileTooLarge, Rejected
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId, VersionId, WorkflowId
from unicon.domain.publication_record import Publication
from unicon.domain.roles import contest_id_of, task_scope
from unicon.domain.run_plan import RunPlan, language_inputs
from unicon.domain.run_results import compilers, groups_of
from unicon.domain.run_task import Run, RunTask
from unicon.domain.submissions import Field, run_fields_of
from unicon.domain.types import Type
from unicon.domain.uploads import Door
from unicon.domain.workflow_definition import RunOutput, RunWorkflow, run_workflow_of
from unicon.domain.yaml_models import InvalidDefinition
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import names
from unicon.services.publications import planning, task_files, workflow_boxes
from unicon.services.publications.planning import PlannedTask

log = get_logger(__name__)

NO_SUCH_CONTEST = names.NO_SUCH_CONTEST
NO_SUCH_TASK = names.NO_SUCH_TASK
NO_SUCH_FILE = "There is no such file."
NO_SUCH_INPUT = "There is no such input."
PUBLIC_MOST = 10 * 1024 * 1024
"""The most bytes of one public file the platform serves a reader."""


@dataclass(frozen=True, slots=True)
class PublishedTask:
    """A task as its live publication froze it; `publications` oldest first."""

    id: TaskId
    name: str
    publication: Publication
    definition: TaskDefinition
    entry: ContestTask | None
    label: str | None = None
    publications: tuple[Publication, ...] = ()


async def contest(ctx: Context, contest: ContestId) -> ContestDefinition:
    """Settings that do not read are no such contest to readers, so their
    errors reach nobody but the log. Those asking at one moment share the read.
    """
    read = partial(ctx.adapters.content.read_file, PLATFORM, contest, CONTEST_FILE)
    try:
        found = await ctx.memo.together(f"published.contest.{contest}", None, read)
    except NotFound as exc:
        raise NotFound(NO_SUCH_CONTEST) from exc
    try:
        return parse_contest(found.content)
    except InvalidDefinition as exc:
        log.warning("published.contest_invalid", contest=contest, problems=len(exc.errors))
        raise NotFound(NO_SUCH_CONTEST) from exc


async def task(
    ctx: Context,
    task: TaskId,
    settings: ContestDefinition | None = None,
    name: str | None = None,
    publications: Sequence[Publication] | None = None,
) -> PublishedTask | None:
    """None while the task has no publication, no name or is not there at
    all. The connection is let go of before Forgejo is read, for its live
    `publications` too unless they are given.
    """
    if name is None:
        name = (await names.names_of(ctx, [task])).get(task)
        if name is None:
            return None
    await ctx.let_go()
    if publications is None:
        try:
            publications = await live(ctx, task)
        except NotFound:
            return None
    if not publications:
        return None
    current = publications[-1]
    definition = await task_files.definition_at(ctx, task, current.version)
    if definition is None:
        return None
    every = tuple(publications)
    if settings is None:
        return PublishedTask(task, name, current, definition, None, publications=every)
    return PublishedTask(
        task,
        name,
        current,
        definition,
        settings.entry(name),
        settings.label_of(name),
        every,
    )


async def live(
    ctx: Context, task: TaskId, made: Sequence[Publication] | None = None
) -> list[Publication]:
    """The task's publications that are its own, oldest first: one a save row
    checks is left out until its check passed, and one checked first even
    with no row at all, as a save that failed after publishing leaves it.
    """
    if made is None:
        made = await ctx.adapters.workspaces.list_publications(task)
    return (await _live(ctx, {task: made}))[task]


async def _live(
    ctx: Context, made: Mapping[TaskId, Sequence[Publication]]
) -> dict[TaskId, list[Publication]]:
    went_live = {
        publication: at is not None
        for publication, at in await ctx.db.execute(
            select(Grading.publication_id, func.max(Grading.live_at))
            .where(Grading.task_id.in_(made), Grading.pipeline == SAVE)
            .group_by(Grading.publication_id)
        )
    }
    return {
        task: [each for each in listed if went_live.get(each.id, not each.checked_first)]
        for task, listed in made.items()
    }


async def tasks(
    ctx: Context, contest: ContestId, settings: ContestDefinition
) -> list[PublishedTask]:
    """In the order the contest's `tasks` list gives, then the rest by name."""
    made = await _published(ctx, contest)
    named = await names.named(ctx, made)
    live = await _live(ctx, made)
    found = [
        published
        for each in named
        if (published := await task(ctx, (id_ := TaskId(each.id)), settings, each.name, live[id_]))
        is not None
    ]
    order = {entry.id: index for index, entry in enumerate(settings.tasks)}
    return sorted(
        found, key=lambda published: (order.get(published.name, len(order)), published.name)
    )


PUBLISHED_KEPT = timedelta(seconds=5)


async def _published(ctx: Context, contest: ContestId) -> dict[TaskId, Sequence[Publication]]:
    """What Forgejo holds of each of the contest's tasks."""
    await ctx.let_go()
    listed = await ctx.memo.remembered(
        _listed_name(contest),
        PUBLISHED_KEPT,
        lambda: ctx.adapters.content.list_tasks(PLATFORM, contest),
    )
    return {task: await _publications(ctx, task) for task in listed}


async def _publications(ctx: Context, task: TaskId) -> Sequence[Publication]:
    """The task's publications at Forgejo, the same for everyone who opens it,
    none for a task not there. One made through this process shows at once, one
    made through another within that time, and whether it is live is the
    database's to say, on every read."""

    async def read() -> Sequence[Publication]:
        try:
            return await ctx.adapters.workspaces.list_publications(task)
        except NotFound:
            return ()

    await ctx.let_go()
    return await ctx.memo.remembered(_publications_name(task), PUBLISHED_KEPT, read)


async def visited_task(
    ctx: Context, visited: TaskId, settings: ContestDefinition
) -> PublishedTask | None:
    """As `task`, but its publications are read once for everyone who visits."""
    live = await _live(ctx, {visited: await _publications(ctx, visited)})
    return await task(ctx, visited, settings, publications=live[visited])


def forget_published(ctx: Context, task: TaskId) -> None:
    """Call after a publication of the task was made at Forgejo."""
    ctx.memo.forget(_listed_name(contest_id_of(task_scope(task))))
    ctx.memo.forget(_publications_name(task))


def _listed_name(contest: ContestId) -> str:
    return f"published.tasks.{contest}"


def _publications_name(task: TaskId) -> str:
    return f"published.publications.{task}"


@dataclass(frozen=True, slots=True)
class TaskForm:
    """What a submission to a task is made of; `parts` counts the parts of
    each input given in parts.
    """

    fields: tuple[Field, ...]
    parts: Mapping[str, int] = field(default_factory=dict)


FORM_KEPT = timedelta(hours=1)
"""A publication never changes, so the time only bounds what is held."""


@dataclass(frozen=True, slots=True)
class RunsHeld:
    """A task's live publication as its contestants' results read it.
    `self_reported` holds the values that read a column the contestant could
    set; `kinds` lets `show` tell a file or folder as one.
    """

    runs: tuple[Run, ...]
    groups: Mapping[str, tuple[Run, ...]] = field(default_factory=dict)
    columns: Mapping[str, Column] = field(default_factory=dict)
    compiling: frozenset[str] = frozenset()
    self_reported: frozenset[str] = frozenset()
    per_run: tuple[str, ...] = ()
    meanings: Mapping[str, tuple[str | None, str | None]] = field(default_factory=dict)
    settings: Mapping[str, object] = field(default_factory=dict)
    kinds: Mapping[str, Type] = field(default_factory=dict)
    outputs: tuple[str, ...] = ()
    value_colours: Mapping[str, Mapping[str, str]] = field(default_factory=dict)

    @property
    def colours(self) -> dict[str, Mapping[str, str]]:
        return {
            name: column.outcomes
            for name, column in self.columns.items()
            if column.outcomes is not None
        }


async def runs_held(ctx: Context, published: PublishedTask) -> RunsHeld:
    """Worked out once, since a publication never changes."""
    version = published.publication.version

    async def read() -> RunsHeld:
        found = await _planned(ctx, published.id, version)
        workflow = await workflow_of(ctx, found.plan)
        return held(published.definition, found.task, found.plan, workflow)

    key = f"published.runs.{published.id}.{version}"
    return await ctx.memo.remembered(key, FORM_KEPT, read)


def held(
    definition: TaskDefinition, task: RunTask, plan: RunPlan, workflow: RunWorkflow
) -> RunsHeld:
    given = {
        name: value for name, value in definition.inputs.items() if name not in plan.contestant
    }
    values = definition.scoring.values
    return RunsHeld(
        task.runs,
        groups_of(definition.scoring, task.runs),
        {name: entry.column() for name, entry in plan.reports.items()},
        compilers(plan),
        task.self_reported_values(),
        tuple(definition.columns),
        {
            name: (output.title, output.unit)
            for name, output in workflow.outputs.items()
            if isinstance(output, RunOutput)
        },
        given,
        {name: each.type for name, each in workflow.inputs.items()},
        tuple(workflow.outputs),
        {
            name: outcomes
            for name in values
            if (column := column_given(name, values)) in plan.reports
            and (outcomes := plan.reports[column].outcomes) is not None
        },
    )


async def workflow_of(ctx: Context, plan: RunPlan) -> RunWorkflow:
    return run_workflow_of(
        await workflow_boxes.WorkflowReader(ctx, PLATFORM).request_at(
            WorkflowId(plan.workflow.id), VersionId(plan.workflow.commit)
        )
    )


async def _planned(ctx: Context, task: TaskId, version: VersionId) -> PlannedTask:
    try:
        return await planning.published_at(ctx, task, version)
    except ValueError as error:
        raise Rejected(f"The publication of {task} at {version} does not read: {error}") from None


async def plan_at(ctx: Context, task: TaskId, version: VersionId) -> RunPlan:
    return (await _planned(ctx, task, version)).plan


async def form(ctx: Context, published: PublishedTask) -> TaskForm:
    async def read() -> TaskForm:
        planned = await plan_at(ctx, published.id, published.publication.version)
        parts = {name: each.parts for name, each in planned.contestant.items() if each.parts}
        fields = run_fields_of(
            planned.contestant, published.definition.inputs, language_inputs(planned)
        )
        return TaskForm(fields, parts)

    key = f"published.form.{published.id}.{published.publication.version}"
    return await ctx.memo.remembered(key, FORM_KEPT, read)


async def statement(ctx: Context, published: PublishedTask) -> str:
    version = published.publication.version

    async def read() -> str:
        try:
            found = await ctx.adapters.content.read_file(
                PLATFORM, published.id, STATEMENT_FILE, at=version
            )
        except NotFound:
            return ""
        return found.content.decode("utf-8", errors="replace")

    key = f"published.statement_text.{published.id}.{version}"
    return await ctx.memo.remembered(key, FORM_KEPT, read)


async def statement_written_at(ctx: Context, task: TaskId, version: VersionId, key: str) -> bool:
    """Read once per process for each `key`, the file's token or a
    publication's id, neither of which ever names other content.
    """

    async def read() -> bool:
        try:
            found = await ctx.adapters.content.read_file(PLATFORM, task, STATEMENT_FILE, at=version)
        except NotFound:
            return False
        return statement_written(found.content)

    return await ctx.memo.remembered(f"published.statement.{task}.{key}", FORM_KEPT, read)


async def results_released(ctx: Context, task: TaskId) -> bool:
    """Read afresh on every call and never kept, so a take-back hides
    `after_release` from every reader at once.
    """
    return await released_since(ctx, task) is not None


async def released_since(ctx: Context, task: TaskId) -> datetime | None:
    """When the release that stands was made, none when the task's latest
    action is not a release.
    """
    latest = (
        await ctx.db.execute(
            select(Release.action, Release.acted_at)
            .where(Release.task_id == task)
            .order_by(Release.seq.desc())
            .limit(1)
        )
    ).one_or_none()
    return latest.acted_at if latest is not None and latest.action == RELEASED else None


@dataclass(frozen=True, slots=True)
class PublicFile:
    """A file a task shows its readers; an upload's own bytes, never its pointer."""

    path: str
    content: bytes


def public_path(path: str) -> str:
    """`NotFound` for a path `check_path` refuses. Whether the task shows it
    is `public_file`'s.
    """
    try:
        check_path(path)
    except InvalidPath:
        raise NotFound(NO_SUCH_FILE) from None
    return path


def shown_now(definition: TaskDefinition, path: str) -> bool:
    """A file under `public/` needs no `show` entry, unless only a check names it."""
    return path.startswith(PUBLIC_FOLDER) and not check_only(definition, path)


async def public_file(ctx: Context, published: PublishedTask, path: str) -> PublicFile:
    """The caller has checked the reader may read the task's statement and
    the path with `public_path`. `PublicFileTooLarge` for one over
    `PUBLIC_MOST` bytes, since a page shows these whole.
    """
    if not shown_now(published.definition, path):
        raise NotFound(NO_SUCH_FILE)
    version = published.publication.version
    await ctx.let_go()

    async def listed() -> frozenset[str]:
        files = await ctx.adapters.content.list_files(PLATFORM, published.id, at=version)
        return frozenset(files.tokens)

    # What a publication holds never changes, so its listing is read once.
    key = f"published.public.{published.id}.{version}"
    try:
        held = await ctx.memo.remembered(key, FORM_KEPT, listed)
    except NotFound:
        raise NotFound(NO_SUCH_FILE) from None
    if path not in held:
        raise NotFound(NO_SUCH_FILE)
    return await _public_bytes(ctx, published.id, path, version)


async def head_public_file(ctx: Context, task: TaskId, path: str) -> PublicFile:
    """The draft a statement being written draws its pictures from, whether
    or not it was ever published. The caller has checked who asks.
    """
    await ctx.let_go()
    try:
        files = await ctx.adapters.content.list_files(PLATFORM, task)
    except NotFound:
        raise NotFound(NO_SUCH_TASK) from None
    if path not in files.tokens or not await _shown_at_head(ctx, task, path, files.version):
        raise NotFound(NO_SUCH_FILE)
    return await _public_bytes(ctx, task, path, files.version)


async def _shown_at_head(ctx: Context, task: TaskId, path: str, version: VersionId) -> bool:
    definition = await task_files.definition_at(ctx, task, version)
    return definition is not None and shown_now(definition, path)


@dataclass(frozen=True, slots=True)
class ShownInput:
    """A file's door, served whole whatever its size, with the name to save
    it under; or a folder's files, by their paths below it.
    """

    door: Door | None = None
    name: str | None = None
    files: tuple[str, ...] = ()


async def task_inputs(
    ctx: Context, published: PublishedTask, *, revealed: bool
) -> run_showing.TaskInputs:
    """`revealed` is whether the task has closed for every contestant; a release
    is read afresh, so a take-back hides at once.
    """
    held = await runs_held(ctx, published)
    return run_showing.task_inputs(
        published.definition.scoring,
        held.groups,
        revealed=revealed,
        released=await results_released(ctx, published.id),
        columns=held.per_run,
        settings=held.settings,
        kinds=held.kinds,
    )


async def shown_input(
    ctx: Context,
    published: PublishedTask,
    shown: tuple[Type, str] | None,
    path: str | None,
    *,
    listing: bool = False,
) -> ShownInput:
    """A `listing` opens no door, so a file answers only its name. `NotFound`
    for an input not shown tells nothing of one hidden.
    """
    if shown is None:
        raise NotFound(NO_SUCH_INPUT)
    kind, at = shown
    task, version = published.id, published.publication.version
    if kind is Type.FILE:
        if path is not None:
            raise NotFound(NO_SUCH_FILE)
        name = at.rsplit("/", 1)[-1]
        if listing:
            return ShownInput(name=name)
        door = await ctx.adapters.content.media_door(PLATFORM, task, at, at=version)
        return ShownInput(door=door, name=name)
    folder = at if at.endswith("/") else f"{at}/"
    held = await ctx.adapters.content.list_files(PLATFORM, task, at=version)
    files = tuple(sorted(each[len(folder) :] for each in held.tokens if each.startswith(folder)))
    if path is None:
        return ShownInput(files=files)
    if path not in files:
        raise NotFound(NO_SUCH_FILE)
    if listing:
        return ShownInput(name=path.rsplit("/", 1)[-1])
    door = await ctx.adapters.content.media_door(PLATFORM, task, f"{folder}{path}", at=version)
    return ShownInput(door=door, name=path.rsplit("/", 1)[-1])


async def _public_bytes(ctx: Context, task: TaskId, path: str, version: VersionId) -> PublicFile:
    try:
        content = await ctx.adapters.content.read_media(
            PLATFORM, task, path, at=version, max_size=PUBLIC_MOST
        )
    except NotFound:
        raise NotFound(NO_SUCH_FILE) from None
    except Rejected:
        log.info("published.public_file_too_large", task=task, path=path)
        raise PublicFileTooLarge(
            f"The file is larger than the {PUBLIC_MOST // (1024 * 1024)} MB Unicon shows on a "
            "page.",
            limit=PUBLIC_MOST,
        ) from None
    return PublicFile(path, content)


EVERY_CONTEST_KEPT = timedelta(seconds=30)
EVERY_CONTEST = "published.every_contest"
CONTESTS_AT_ONCE = 6
"""Of the 8 calls a process may have at Forgejo at a time."""


async def every_contest_kept(ctx: Context) -> list[tuple[ContestId, ContestDefinition]]:
    """It costs Forgejo a read for each contest whoever asks, and is read as the
    platform, so one answer serves everybody, and each person's own
    filtering happens after. A change saved through this process shows at
    once; one saved through another within that time.
    """
    return await ctx.memo.remembered(EVERY_CONTEST, EVERY_CONTEST_KEPT, lambda: every_contest(ctx))


def forget_contests(ctx: Context) -> None:
    """Call after a contest's settings changed at Forgejo."""
    ctx.memo.forget(EVERY_CONTEST)


async def every_contest(ctx: Context) -> list[tuple[ContestId, ContestDefinition]]:
    """Newest start first. A contest Forgejo fails on is left out and logged,
    so one broken place does not hide the rest.
    """
    contests = await names.contest_ids(ctx)
    await ctx.let_go()
    turns = asyncio.Semaphore(CONTESTS_AT_ONCE)

    async def read(contest_id: ContestId) -> tuple[ContestId, ContestDefinition] | None:
        async with turns:
            try:
                return contest_id, await contest(ctx, contest_id)
            except PortError as exc:
                log.warning(
                    "published.contest_unreadable", contest=contest_id, error=type(exc).__name__
                )
                return None

    found = await asyncio.gather(*map(read, contests))
    return sorted(
        (pair for pair in found if pair is not None),
        key=lambda pair: (pair[1].start, pair[0]),
        reverse=True,
    )

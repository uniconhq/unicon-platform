"""Every read of a save, made once at its start."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import exists, select

from unicon.db.tables import Grading, Upload
from unicon.db.tables.gradings import FRONT
from unicon.domain.ci_files.task_file import ReadTask
from unicon.domain.content import Edit, FileSet, Uploaded, WrittenEdit
from unicon.domain.definitions import (
    CONTEST_FILE,
    STATEMENT_FILE,
    ContestDefinition,
    ContestTask,
    parse_contest,
    statement_written,
)
from unicon.domain.environment import EnvironmentLock
from unicon.domain.errors import Conflict, InvalidInputs, NotFound, PortError, UploadNotReady
from unicon.domain.grading import GradingStatus
from unicon.domain.identity import PLATFORM, Identity
from unicon.domain.ids import ContestId, OrgId, TaskId
from unicon.domain.machines import Machine, Pool
from unicon.domain.publication_record import Publication
from unicon.domain.release import Extension
from unicon.domain.roles import contest_id_of, task_scope
from unicon.domain.uploads import (
    ATTRIBUTES_FILE,
    UploadStatus,
    pointer_text,
    read_pointer,
    refuse_pointer,
)
from unicon.domain.workflows import Yanked
from unicon.domain.yaml_models import InvalidDefinition
from unicon.port.uploads import TaskPlace
from unicon.runtime.context import Context
from unicon.services import grading, machines, names, uploads, workflows
from unicon.services.access import Organiser
from unicon.services.publications import contestant_view, planning, task_files, timelines
from unicon.services.publications.planning import PlannedTask, Sources
from unicon.services.tasks.save.records import RequestEdit

REQUEST_MOVED = "The task's settings have changed since they were read."


@dataclass(frozen=True, slots=True)
class History:
    """A task's contest and publications, and what contestants have had of them.
    `contest` is none when its settings do not read. `own` are the
    publications that went live, and `planned` the live one, none when it no
    longer plans."""

    now: datetime
    name: str | None
    contest: ContestDefinition | None
    made: tuple[Publication, ...]
    own: tuple[Publication, ...]
    planned: PlannedTask | None
    graded_under: frozenset[str]
    releases: Sequence[tuple[datetime, datetime | None]]
    extensions: Sequence[Extension]

    @property
    def live(self) -> Publication | None:
        """The publication contestants are graded on. One still checked, or
        refused, is not it."""
        return self.own[-1] if self.own else None

    @property
    def entry(self) -> ContestTask | None:
        if self.contest is None or self.name is None:
            return None
        return self.contest.entry(self.name)


@dataclass(frozen=True, slots=True)
class CheckInputs:
    """What checking a task the way a save does reads. `yanked` is by each
    workflow's key, then version."""

    history: History
    sources: Sources
    yanked: Mapping[str, Mapping[str, Yanked]]
    submitted: bool
    statement_written: bool


@dataclass(frozen=True, slots=True)
class Loaded:
    """What a save reads. `at_head` is the task its request is saved over;
    `machines` are those of the contest's pool, none when the CI does not
    answer; `regrade_owed` is that the live publication's own regrade never
    ran."""

    check: CheckInputs
    at_head: ReadTask
    pool: Pool
    machines: list[Machine] | None
    regrade_owed: bool

    @property
    def history(self) -> History:
        return self.check.history

    @property
    def head(self) -> FileSet:
        return self.check.sources.files.head


async def load(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    changes: Mapping[str, Edit],
    request: RequestEdit | None,
    *,
    as_: Identity,
    lock: EnvironmentLock | None,
) -> Loaded:
    """`lock` is one just prepared, over the one the task holds."""
    edits = await _resolved(ctx, organiser, task, changes)
    head = await ctx.adapters.content.list_files(as_, task)
    if request is not None and request.token != task_files.request_token(head):
        raise Conflict(REQUEST_MOVED)
    at_head = await task_files.read_listed(ctx, task, head)
    if lock is None and at_head.lock is not None:
        # The nightly cleanup takes packages no commit names, so they are prepared again.
        named = await ctx.adapters.uploads.names_packages(at_head.lock.pieces())
        lock = at_head.lock if named else None
    settings = dict(request.request) if request is not None else at_head.request
    check = await load_check(ctx, as_, task, head, edits, settings, lock)
    contest, live = check.history.contest, check.history.live
    pool = contest.machines if contest is not None else Pool.OURS
    try:
        held = await machines.pool_machines(ctx, OrgId(task_scope(task).org), pool)
    except PortError:
        held = None
    owed = live is not None and live.grading_changed and await grading.behind(ctx, task, live.id)
    return Loaded(check, at_head, pool, held, owed)


async def load_check(
    ctx: Context,
    as_: Identity,
    task: TaskId,
    head: FileSet,
    edits: Mapping[str, WrittenEdit],
    request: Mapping[str, Any],
    lock: EnvironmentLock | None,
    made: Sequence[Publication] | None = None,
) -> CheckInputs:
    """`made` is every publication of the task, when already listed."""
    sources = await planning.read_sources(ctx, as_, task, head, edits, request, lock)
    if STATEMENT_FILE in edits:
        written = statement_written(edits[STATEMENT_FILE].content)
    else:
        token = head.tokens.get(STATEMENT_FILE)
        written = token is not None and await contestant_view.statement_written_at(
            ctx, task, head.version, token
        )
    return CheckInputs(
        await load_history(ctx, task, made),
        sources,
        await workflows.yanks_of(ctx, [*sources.uses().values()]),
        bool(await ctx.db.scalar(select(exists().where(Grading.task_id == task, FRONT)))),
        written,
    )


async def load_history(
    ctx: Context, task: TaskId, made: Sequence[Publication] | None = None
) -> History:
    if made is None:
        made = await ctx.adapters.workspaces.list_publications(task)
    own = await contestant_view.live(ctx, task, made)
    planned = None
    if own:
        try:
            planned = await planning.published_at(ctx, task, own[-1].version)
        except ValueError:
            planned = None
    contest = contest_id_of(task_scope(task))
    graded_under = await ctx.db.scalars(
        select(Grading.publication_id)
        .where(Grading.task_id == task, Grading.status == GradingStatus.DONE, FRONT)
        .distinct()
    )
    return History(
        ctx.now,
        (await names.names_of(ctx, [task])).get(task),
        # As the platform: an organiser of the task alone may not read it.
        await _contest(ctx, contest),
        tuple(made),
        tuple(own),
        planned,
        frozenset(graded_under),
        await timelines.released_periods(ctx, task),
        await timelines.every_extension(ctx, contest),
    )


async def _contest(ctx: Context, contest: ContestId) -> ContestDefinition | None:
    try:
        found = await ctx.adapters.content.read_file(PLATFORM, contest, CONTEST_FILE)
        return parse_contest(found.content)
    except NotFound, InvalidDefinition:
        return None


async def _resolved(
    ctx: Context, organiser: Organiser, task: TaskId, changes: Mapping[str, Edit]
) -> dict[str, WrittenEdit]:
    """An edit naming an upload becomes the pointer to it, and the upload is
    marked as taken by this save. Typed content that reads as a pointer is
    refused unless it points to an object the task already holds, as a
    rollback or a file saved back unchanged writes.

    A pointer names bytes by their hash alone, and a grading machine serves
    one from the org's shared store without asking Forgejo, so the only
    pointers in any repository are the ones written here, for objects Forgejo
    has confirmed belong to it.
    """
    named = {edit.content.upload for edit in changes.values() if isinstance(edit.content, Uploaded)}
    rows = await uploads.for_save(ctx, organiser.identity.user_id, task, named)
    objects = {
        path: found
        for path, edit in changes.items()
        if (found := _object(path, edit.content, rows)) is not None
    }
    held = await _held(ctx, organiser, task, objects)
    if unsent := sorted(str(row.id) for row in rows.values() if (row.digest, row.size) not in held):
        raise UploadNotReady(
            "A file has not finished uploading. Save again once it has.", uploads=unsent
        )
    for row in rows.values():
        row.status = UploadStatus.CONSUMED
    if rows:
        await ctx.db.flush()
    resolved: dict[str, WrittenEdit] = {}
    for path, edit in changes.items():
        content = edit.content
        if objects.get(path) in held:
            content = pointer_text(*objects[path])
        elif isinstance(content, bytes):
            refuse_pointer(path, content)
        assert not isinstance(content, Uploaded)
        resolved[path] = WrittenEdit(content, edit.token)
    return resolved


def _object(
    path: str, content: bytes | Uploaded | None, rows: Mapping[uuid.UUID, Upload]
) -> tuple[str, int] | None:
    """The digest and size of the large file an edit names, by its upload or as
    a pointer typed; none for any other edit."""
    if isinstance(content, Uploaded):
        row = _upload(path, rows.get(content.upload))
        return row.digest, row.size
    if content is None or path.rsplit("/", 1)[-1] == ATTRIBUTES_FILE:
        return None
    return read_pointer(content)


async def _held(
    ctx: Context, organiser: Organiser, task: TaskId, objects: Mapping[str, tuple[str, int]]
) -> set[tuple[str, int]]:
    """Those of `objects`, each a digest and its size, the task's store holds."""
    sizes = dict(objects.values())
    if not sizes:
        return set()
    try:
        missing = await ctx.adapters.uploads.missing(
            TaskPlace(task), as_=organiser.identity, objects=sizes
        )
    except PortError as exc:
        raise uploads.forgejo_failure(exc, "uploads.verify_failed", task=task) from None
    return {(digest, size) for digest, size in sizes.items() if digest not in missing}


def _upload(path: str, row: Upload | None) -> Upload:
    if row is None or row.status not in (UploadStatus.WAITING, UploadStatus.VERIFIED):
        raise InvalidInputs(
            "That upload is not one of yours for this task.",
            errors=[{"input": path, "message": "There is no such upload."}],
        )
    if row.repo_path != path:
        raise InvalidInputs(
            f"That upload was made for {row.repo_path}, not {path}. Upload the file again here.",
            errors=[{"input": path, "message": "This upload was made for another file."}],
        )
    return row

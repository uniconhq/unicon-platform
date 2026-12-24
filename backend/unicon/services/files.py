"""A contest's or a task's files, read through the port as the organiser, so
the git host's own permission check stays underneath the platform's, and written by
the platform with the organiser as the change's author, so the history is theirs.

No role at the git host writes these files, so the checks here are the only gate
for an organiser's edits. A contest's rollback is not an undo: the old file is
written back as a new change, so the history stays whole.
"""

from dataclasses import dataclass, replace

from unicon.domain.ci_files.task_file import unicon_writes
from unicon.domain.content import (
    SMALL_FILE,
    Change,
    ConflictToken,
    Edit,
    EntryKind,
    File,
    TreeEntry,
    check_path,
    check_written_path,
    in_ci_folder,
    start_of,
)
from unicon.domain.contest_changes import contest_changes
from unicon.domain.definitions import (
    CONTEST_FILE,
    ContestDefinition,
    admin_only_changes,
    admin_only_refusal,
    parse_contest,
)
from unicon.domain.errors import AdminOnly, ConfirmationRequired, Conflict, NotFound, PortError
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, OrgId, TaskId, VersionId, is_commit
from unicon.domain.release import has_started
from unicon.domain.roles import Role, ScopeKind, holds, scope_of_place, task_scope
from unicon.domain.uploads import (
    Door,
    may_be_pointer,
    refuse_pointer,
    upload_info,
)
from unicon.domain.yaml_models import InvalidDefinition, mapping_or_empty
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import locks, machines, names, users
from unicon.services.access import Organiser, require
from unicon.services.contestants import places
from unicon.services.publications import contestant_view, timelines
from unicon.services.results import leaderboards
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import Draft, Published
from unicon.services.tasks.save.records import Preparing

log = get_logger(__name__)

Place = ContestId | TaskId

NO_SUCH_VERSION = "The task has no such version."


@dataclass(frozen=True, slots=True)
class Written:
    """A contest's file written, with the notes the check makes on
    `contest.yaml`.
    """

    version: VersionId
    notes: tuple[str, ...] = ()


@action
async def read(
    ctx: Context, organiser: Organiser, place: Place, path: str, at: VersionId | None = None
) -> File:
    """An upload's content is the pointer; its bytes are in the git host's
    large-file store.
    """
    require(organiser, scope_of_place(place), Role.OBSERVER)
    found = await ctx.adapters.content.read_file(organiser.identity, place, check_path(path), at=at)
    return replace(found, upload=upload_info(found.content))


@action
async def download(
    ctx: Context, organiser: Organiser, task: TaskId, path: str, at: VersionId
) -> Door:
    """Where the proxy fetches one file of the task whole at the version
    `at`, to stream it whatever its size. `NotFound` for a version that is
    not a commit's id, which the git host would read as a name. Whether the file
    is there is the git host's to answer when the proxy asks.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    if not is_commit(at):
        raise NotFound(NO_SUCH_VERSION)
    door = await ctx.adapters.content.media_door(organiser.identity, task, check_path(path), at=at)
    log.info("files.download_opened", task=task, user_id=organiser.user.id)
    return door


@action
async def tree(
    ctx: Context, organiser: Organiser, place: Place, path: str = ""
) -> tuple[TreeEntry, ...]:
    """Each small text file comes with its `start`, so a folder of a
    hundred tests is one listing and not one read per file. Every file of at
    most `SMALL_FILE` bytes is read in one batch, which also tells a typed
    file from an upload; a pointer-sized one the batch did not answer for is
    read alone.
    """
    require(organiser, scope_of_place(place), Role.OBSERVER)
    folder = check_path(path) if path else ""
    entries = await ctx.adapters.content.list_tree(organiser.identity, place, folder)
    small = {
        ConflictToken(entry.token)
        for entry in entries
        if entry.kind is EntryKind.FILE
        and entry.token is not None
        and entry.size is not None
        and entry.size <= SMALL_FILE
    }
    blobs = await ctx.adapters.content.read_blobs(organiser.identity, place, small) if small else {}
    ours = unicon_writes if scope_of_place(place).kind is ScopeKind.TASK else in_ci_folder
    found: list[TreeEntry] = []
    for listed in entries:
        entry = replace(listed, unicon=ours(listed.path))
        content = blobs.get(ConflictToken(entry.token)) if entry.token is not None else None
        if content is None:
            found.append(await _with_upload(ctx, organiser, place, entry))
            continue
        upload = upload_info(content)
        found.append(
            replace(entry, upload=upload)
            if upload is not None
            else replace(entry, start=start_of(content))
        )
    return tuple(found)


async def _with_upload(
    ctx: Context, organiser: Organiser, place: Place, entry: TreeEntry
) -> TreeEntry:
    if entry.kind is not EntryKind.FILE or not may_be_pointer(entry.size):
        return entry
    try:
        found = await ctx.adapters.content.read_file(organiser.identity, place, entry.path)
    except NotFound:
        return entry
    return replace(entry, upload=upload_info(found.content))


@action
async def history(
    ctx: Context, organiser: Organiser, place: Place, path: str | None = None
) -> tuple[Change, ...]:
    """A version's author is named whether or not they still hold a role at
    the place, since a history that cannot name its authors is no true
    record. One the git host gives an id for and no name is looked up once.
    """
    require(organiser, scope_of_place(place), Role.OBSERVER)
    changes = await ctx.adapters.content.history(
        organiser.identity, place, check_path(path) if path is not None else None
    )
    unnamed = dict.fromkeys(
        change.author_id
        for change in changes
        if change.author_id is not None and change.author is None
    )
    if not unnamed:
        return changes
    await ctx.let_go()
    names: dict[int, str | None] = {}
    for author in unnamed:
        try:
            names[author] = (await users.find(ctx, author)).username
        except PortError:
            names[author] = None
    return tuple(
        replace(change, author=names[change.author_id]) if change.author_id in names else change
        for change in changes
    )


@action
async def write(
    ctx: Context,
    organiser: Organiser,
    place: Place,
    path: str,
    content: bytes,
    expected: ConflictToken | None,
    *,
    message: str | None = None,
    confirm: bool = False,
    asked: str | None = None,
    keep_as_draft: bool = False,
) -> Written | Published | Draft | Preparing:
    """`expected` is the token it was read with, none for a new file; a
    file that has moved since is `Conflict`. A write to a task is a save.
    """
    scope = scope_of_place(place)
    require(organiser, scope, Role.MANAGER)
    check_written_path(path)
    if scope.kind is ScopeKind.TASK:
        return await task_save.save(
            ctx,
            organiser,
            TaskId(place),
            {path: Edit(content, expected)},
            confirm=confirm,
            asked=asked,
            keep_as_draft=keep_as_draft,
            message=message,
        )
    return await _write_contest(
        ctx, organiser, ContestId(place), path, content, expected, message, confirm, asked
    )


async def _write_contest(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    path: str,
    content: bytes,
    expected: ConflictToken | None,
    message: str | None,
    confirm: bool,
    asked: str | None,
) -> Written:
    scope = scope_of_place(contest)
    refuse_pointer(path, content)
    notes: list[str] = []
    returned: list[TaskId] = []
    if path == CONTEST_FILE:
        after = parse_contest(content)
        await locks.hold_rules(ctx, contest)
        try:
            current = await ctx.adapters.content.read_file(organiser.identity, contest, path)
        except NotFound:
            current = None
        before = current.content if current is not None else None
        basis = (
            current.version
            or (await ctx.adapters.content.list_files(organiser.identity, contest)).version
            if current is not None
            else (await ctx.adapters.content.list_files(organiser.identity, contest)).version
        )
        if confirm and asked is not None and asked != basis:
            raise Conflict(
                "The contest changed since this question was asked. Reload it and save again."
            )
        if not holds(organiser.grants, scope, Role.ADMIN):
            keys = admin_only_changes(
                "contest", mapping_or_empty(before), mapping_or_empty(content)
            )
            if keys:
                log.info("files.refused", place=contest, keys=keys, user_id=organiser.user.id)
                raise AdminOnly(admin_only_refusal(scope.name, keys), keys=keys)
        standing = await _last_read(ctx, organiser, contest, before)
        timeline = await timelines.check_contest(ctx, contest, standing, after)
        problems = timeline.problems
        checked = await leaderboards.check_contest(ctx, contest, standing, after)
        problems += checked.problems
        notes = [*checked.notes, *await machines.pool_notes(ctx, OrgId(scope.org), after.machines)]
        if problems:
            raise InvalidDefinition(CONTEST_FILE, problems)
        hiding = (*timeline.hiding, *checked.hiding)
        if not confirm:
            changes = (
                contest_changes(standing, after)
                if standing is not None and has_started(standing, ctx.now)
                else ()
            )
            if changes or hiding:
                raise ConfirmationRequired(
                    " ".join(["This save asks first.", *changes, "Save it?"]),
                    hiding=tuple(hiding),
                    changes=list(changes),
                    asked=str(basis),
                )
        withdrawn = {entry.id for entry in standing.tasks if entry.withdrawn} if standing else set()
        put_back = [
            entry.id for entry in after.tasks if entry.id in withdrawn and not entry.withdrawn
        ]
        returned = list((await names.task_ids(ctx, contest, put_back)).values())
    version = await ctx.adapters.content.write_file(
        PLATFORM,
        contest,
        path,
        content,
        message=message or f"Update {path}",
        expected=expected,
        author=organiser.user.id,
    )
    if path == CONTEST_FILE:
        contestant_view.forget_contests(ctx)
        # A task put back by hand gets its places as `put_back` makes them.
        for task in returned:
            places.ahead_at(ctx, task)
    log.info("files.written", place=contest, path=path, version=version, user_id=organiser.user.id)
    return Written(version, tuple(notes))


@action
async def rollback(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    path: str,
    version: VersionId,
    expected: ConflictToken | None,
    *,
    message: str | None = None,
    confirm: bool = False,
    asked: str | None = None,
) -> Written:
    """`NotFound` when the file was not there at that version."""
    require(organiser, scope_of_place(contest), Role.MANAGER)
    check_written_path(path)
    old = await ctx.adapters.content.read_file(organiser.identity, contest, path, at=version)
    written = await _write_contest(
        ctx,
        organiser,
        contest,
        path,
        old.content,
        expected,
        message or f"Roll back {path} to {version}",
        confirm,
        asked,
    )
    log.info("files.rolled_back", place=contest, path=path, to=version, user_id=organiser.user.id)
    return written


SETTINGS_LOOKED_BACK = 50
"""How many earlier versions of `contest.yaml` a save looks back through."""


async def _last_read(
    ctx: Context, organiser: Organiser, contest: ContestId, before: bytes | None
) -> ContestDefinition | None:
    """When the ones a save replaces do not read, the latest earlier
    version's that do, since what contestants already have does not depend on
    whether yesterday's file reads.
    """
    found = _parsed(before)
    if found is not None or before is None:
        return found
    changes = await ctx.adapters.content.history(organiser.identity, contest, CONTEST_FILE)
    for change in changes[1 : SETTINGS_LOOKED_BACK + 1]:
        try:
            older = await ctx.adapters.content.read_file(
                organiser.identity, contest, CONTEST_FILE, at=change.version
            )
        except NotFound:
            continue
        found = _parsed(older.content)
        if found is not None:
            return found
    return None


def _parsed(content: bytes | None) -> ContestDefinition | None:
    if content is None:
        return None
    try:
        return parse_contest(content)
    except InvalidDefinition:
        return None

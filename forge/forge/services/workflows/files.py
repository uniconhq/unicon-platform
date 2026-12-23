"""A workflow's files: listing, reading and downloading them, and the changes
a save makes to them.
"""

from collections.abc import Mapping
from dataclasses import replace

from forge.domain.ci_files.main_file import MAIN_FILE
from forge.domain.content import (
    UNTOKENED_FILE,
    UNTOKENED_REMOVAL,
    Edit,
    EntryKind,
    File,
    TreeEntry,
    Uploaded,
    WrittenEdit,
    check_path,
    check_written_path,
)
from forge.domain.errors import Forbidden, InvalidInputs, NotFound, UploadNotReady
from forge.domain.identity import AsUser, Identity
from forge.domain.ids import VersionId, WorkflowId
from forge.domain.sessions import Session
from forge.domain.uploads import (
    Door,
    UploadStatus,
    filename_problem,
    may_be_pointer,
    pointer_text,
    refuse_pointer,
    upload_info,
)
from forge.domain.workflow_definition import forge_writes, parse_workflow_ref
from forge.log import get_logger
from forge.port.uploads import WorkflowPlace
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import names, part_uploads, sessions, uploads
from forge.services.workflows.owners import as_user, not_readable, place_of, writer_at

log = get_logger(__name__)


@action
async def start_part_file(
    ctx: Context, session: Session, owner: str, name: str, *, path: str, digest: str, size: int
) -> part_uploads.Transfer:
    writer = await writer_at(ctx, session, owner)
    workflow = await place_of(ctx, owner, name)
    _file_path(path)
    return await part_uploads.start(
        ctx, writer.identity, WorkflowPlace(workflow), path=path, digest=digest, size=size
    )


@action
async def transfer_place(ctx: Context, session: Session, owner: str, name: str) -> WorkflowPlace:
    """Resolve the place an owned transfer is constrained to by its route."""
    await sessions.authenticate(ctx, session.id)
    return WorkflowPlace(await place_of(ctx, owner, name))


@action
async def read_file(ctx: Context, session: Session, owner: str, name: str, path: str) -> File:
    as_, workflow, head = await _files_head(ctx, session, owner, name)
    file = await ctx.adapters.workflows.read_workflow_at(as_, workflow, head, check_path(path))
    return replace(file, upload=upload_info(file.content), version=head)


async def _files_head(
    ctx: Context, session: Session, owner: str, name: str
) -> tuple[AsUser, WorkflowId, VersionId]:
    as_ = await as_user(ctx, session)
    workflow = await place_of(ctx, owner, name)
    try:
        await ctx.adapters.workflows.describe_workflow(as_, workflow)
    except NotFound, Forbidden:
        raise not_readable(owner, name) from None
    writer = await writer_at(ctx, session, owner)
    head, _ = await ctx.adapters.workflows.read_workflow_draft(writer.identity, workflow, MAIN_FILE)
    return writer.identity, workflow, head


@action
async def files(
    ctx: Context, session: Session, owner: str, name: str, path: str = ""
) -> tuple[TreeEntry, ...]:
    as_, workflow, head = await _files_head(ctx, session, owner, name)
    return await _listing(ctx, as_, workflow, head, path)


@action
async def version_files(
    ctx: Context, session: Session, ref: str, path: str = ""
) -> tuple[TreeEntry, ...]:
    """Anyone who may read the version may see what it ships with."""
    as_, workflow, at = await _version_at(ctx, session, ref)
    return await _listing(ctx, as_, workflow, at, path)


@action
async def version_download(ctx: Context, session: Session, ref: str, path: str) -> Door:
    """Read at the commit the version names and never at a commit given, so
    no draft is reached through it. Whether the file is there is Forgejo's
    to answer when the proxy asks.
    """
    as_, workflow, at = await _version_at(ctx, session, ref)
    door = await ctx.adapters.workflows.workflow_media_door(as_, workflow, at, check_path(path))
    log.info("workflows.download_opened", workflow=workflow, user_id=session.user_id)
    return door


@action
async def draft_download(ctx: Context, session: Session, owner: str, name: str, path: str) -> Door:
    as_, workflow, head = await _files_head(ctx, session, owner, name)
    door = await ctx.adapters.workflows.workflow_media_door(as_, workflow, head, check_path(path))
    log.info("workflows.download_opened", workflow=workflow, user_id=session.user_id)
    return door


async def _version_at(
    ctx: Context, session: Session, ref: str
) -> tuple[AsUser, WorkflowId, VersionId]:
    found = parse_workflow_ref(ref)
    as_ = await as_user(ctx, session)
    try:
        workflow = await names.workflow_id(ctx, found)
        at = await ctx.adapters.workflows.workflow_version(as_, workflow, found.version)
    except NotFound, Forbidden:
        raise not_readable(found.owner, f"{found.name}@{found.version}") from None
    return as_, workflow, at


async def _listing(
    ctx: Context, as_: Identity, workflow: WorkflowId, at: VersionId, path: str
) -> tuple[TreeEntry, ...]:
    folder = check_path(path) + "/" if path else ""
    listed = await ctx.adapters.workflows.workflow_files(as_, workflow, at)
    entries: dict[str, TreeEntry] = {}
    for held, token in sorted(listed.tokens.items()):
        if not held.startswith(folder):
            continue
        rest = held[len(folder) :]
        if "/" in rest:
            directory = folder + rest.split("/", 1)[0]
            entries[directory] = TreeEntry(
                directory, EntryKind.DIRECTORY, forge=forge_writes(directory)
            )
        else:
            info = None
            if may_be_pointer(listed.sizes.get(held)):
                read = await ctx.adapters.workflows.read_workflow_at(as_, workflow, at, held)
                info = upload_info(read.content)
            entries[held] = TreeEntry(
                held,
                EntryKind.FILE,
                size=listed.sizes.get(held),
                token=str(token),
                upload=info,
                version=at,
                forge=forge_writes(held),
            )
    return tuple(entries.values())


def _file_path(path: str) -> None:
    check_written_path(path)
    if forge_writes(path):
        kept = f"Unicon writes {path} from the workflow's steps, so it can't be edited."
        raise InvalidInputs(kept, errors=[{"input": path, "message": kept}])
    for part in path.split("/"):
        if problem := filename_problem(part):
            raise InvalidInputs(problem, errors=[{"input": path, "message": problem}])


async def file_edits(
    ctx: Context, as_: AsUser, workflow: WorkflowId, changes: Mapping[str, Edit]
) -> dict[str, WrittenEdit]:
    rows = await uploads.workflow_uploads(
        ctx,
        as_.user_id,
        workflow,
        {edit.content.upload for edit in changes.values() if isinstance(edit.content, Uploaded)},
    )
    resolved: dict[str, WrittenEdit] = {}
    for path, edit in changes.items():
        _file_path(path)
        content = edit.content
        if content is None and edit.token is None:
            raise InvalidInputs(
                UNTOKENED_REMOVAL, errors=[{"input": path, "message": UNTOKENED_FILE}]
            )
        if isinstance(content, Uploaded):
            row = rows.get(content.upload)
            if (
                row is None
                or row.repo_path != path
                or row.status not in (UploadStatus.WAITING, UploadStatus.VERIFIED)
            ):
                raise InvalidInputs(
                    "There is no such upload for this workflow and path.",
                    errors=[{"input": path, "message": "There is no such upload."}],
                )
            if not await uploads.holds(ctx, WorkflowPlace(workflow), as_, row):
                raise UploadNotReady(
                    "The file has not finished uploading. Save again once it has.",
                    uploads=[str(row.id)],
                )
            row.status = UploadStatus.CONSUMED
            content = pointer_text(row.digest, row.size)
        elif content is not None:
            refuse_pointer(path, content)
        resolved[path] = WrittenEdit(content, edit.token)
    await ctx.db.flush()
    return resolved

"""A person's files on their way into the platform, which never pass through
it: the browser asks for a slot, sends the bytes through the upload door to the
git host's large-file store, and says when they are there.

`door` answers with the person's own credential, so the git host's check of their
write access is the backstop under the platform's. `complete` never answers
that an upload was rejected: the git host keeps nothing that did not hash to the
digest in its address.

An upload is its owner's alone: every read of one is by its id, its owner and
its task together, and one that is someone else's is no such upload.
"""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, tuple_

from forge.db.tables import Upload as UploadRow
from forge.domain import uploads as rules
from forge.domain.definitions import FILE_CEILING, SUBMISSION_CEILING
from forge.domain.errors import (
    Forbidden,
    InvalidInputs,
    NotFound,
    PortError,
    Rejected,
    TooLarge,
    Unavailable,
    UploadLimit,
    UploadNotReady,
)
from forge.domain.identity import AsUser
from forge.domain.ids import TaskId, WorkflowId, new_id
from forge.domain.sessions import Session
from forge.domain.submissions import Field, path_problem
from forge.domain.uploads import Door, UploadPurpose, UploadStatus
from forge.domain.yaml_models import size_in_words
from forge.log import get_logger
from forge.port.uploads import SubmissionPlace, UploadPlace
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import locks, sessions
from forge.services.entrants import submitters
from forge.services.publications import entrant_view
from forge.services.release import SeenTask

log = get_logger(__name__)

NO_SUCH_UPLOAD = "There is no such upload."
FORGEJO_UNAVAILABLE = "The file store did not answer. Try again in a moment."
FORGEJO_REFUSED = "The file store would not take this file. Try again, or tell the organisers."
NO_SUCH_PLACE = "There is nowhere for that file to go."
DOOR_REFUSED = "That upload cannot be sent. Start the upload again."


@dataclass(frozen=True, slots=True)
class Slot:
    """`ready` is true for a file the git host already holds, which is sent
    again by sending nothing.
    """

    id: uuid.UUID
    url: str | None
    expires_at: datetime
    ready: bool


@dataclass(frozen=True, slots=True)
class Upload:
    """Where one upload stands."""

    id: uuid.UUID
    task: TaskId
    input: str
    filename: str
    content_type: str | None
    size: int
    sha256: str
    status: UploadStatus


def door_url(upload: uuid.UUID) -> str:
    """The proxy matches this path and asks `door`; nothing of the
    browser's request decides where the bytes land.
    """
    return f"/-/uploads/{upload}"


@action
async def slot(
    ctx: Context,
    seen: SeenTask,
    *,
    input: str,
    filename: str,
    size: int,
    sha256: str,
    content_type: str | None = None,
    part: int | None = None,
    arrived: datetime | None = None,
) -> Slot:
    """`part` names which part of an input given in parts; without it the
    largest part's size applies.
    """
    arrived = submitters.arrival(ctx, arrived)
    task = seen.task
    person = await submitters.person(ctx, seen)
    _, workspace = submitters.refuse(person, at=arrived)
    form = await entrant_view.form(ctx, person.published)
    entry = _file_input(form.fields, input)
    _refuse_file(entry, filename, size, sha256, content_type)
    limit = min(_part_limit(entry, part), FILE_CEILING)
    if size > limit:
        raise TooLarge(
            f"The file is larger than the {size_in_words(limit)} allowed. Choose a smaller file.",
            limit=limit,
            input=entry.id,
            part=part,
        )
    # An object belongs to a repository at the git host, so the place has to be
    # there before any bytes are sent. A row for this task means an earlier slot
    # made it, so a submission of twenty files costs one call between them and
    # not one each. Two first slots at once both make it, which is making it once.
    opened = not await _asked_before(ctx, person.session.user_id, task, since=person.since)
    if opened:
        await submitters.open_place(ctx, person)
    place = SubmissionPlace(workspace, task)
    as_ = AsUser(person.session.user_id, await sessions.credential_for(ctx, person.session.id))
    # Asked before anything is held, since opening the place takes seconds.
    await ctx.let_go()
    try:
        already = await _holds(ctx, place, as_, sha256, size, task=task)
    except Forbidden, NotFound:
        if opened:
            raise
        # A change to the team or a removal of the task that stopped halfway
        # took this person's access or the place, and left the row.
        await submitters.open_place(ctx, person)
        already = await _holds(ctx, place, as_, sha256, size, task=task)
    await clear_expired(ctx, person.session.user_id, UploadPurpose.SUBMISSION)
    await _refuse_open(
        ctx,
        person.session.user_id,
        task,
        size,
        rules.open_bytes(
            min(sum(_allowance(field) for field in form.fields if field.files), SUBMISSION_CEILING)
        ),
    )
    return await _record(
        ctx,
        already=already,
        user_id=person.session.user_id,
        task=task,
        input_id=entry.id,
        filename=filename,
        content_type=content_type,
        size=size,
        digest=sha256,
    )


async def for_save(
    ctx: Context, user_id: int, task: TaskId, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, UploadRow]:
    """Held until the unit of work ends. One that is someone else's or for
    another task is left out.
    """
    if not ids:
        return {}
    rows = (
        await ctx.db.execute(
            select(UploadRow)
            .where(
                UploadRow.id.in_(list(ids)),
                UploadRow.owner_user_id == user_id,
                UploadRow.task_id == task,
                UploadRow.purpose == UploadPurpose.TASK_FILE,
            )
            .order_by(UploadRow.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return {row.id: row for row in rows}


@action
async def complete(ctx: Context, seen: SeenTask, upload: uuid.UUID) -> Upload:
    """The signed-in person says the upload's bytes are there."""
    user_id = seen.session.user_id
    row = await _mine(ctx, user_id, seen.task, upload)
    if row is None:
        raise NotFound(NO_SUCH_UPLOAD)
    if row.status != UploadStatus.WAITING:
        return view(row)
    as_ = AsUser(user_id, await sessions.credential_for(ctx, seen.session.id))
    if not await holds(ctx, await _place_of(ctx, row, user_id), as_, row):
        raise UploadNotReady(
            "The file has not finished uploading. Try again once it has.", uploads=[str(upload)]
        )
    row.status = UploadStatus.VERIFIED
    await ctx.db.flush()
    log.info("uploads.completed", upload=str(upload), size=row.size, user_id=user_id)
    return view(row)


@action
async def door(ctx: Context, session: Session, upload: uuid.UUID, *, length: int) -> Door:
    """Answered for the proxy before it reads the body. Everything else is
    `Forbidden` with no reason, since the browser learns where the upload
    stands by asking for it; the log says which it was.
    """
    fresh = await sessions.authenticate(ctx, session.id)
    row = (
        await ctx.db.execute(
            select(UploadRow).where(
                UploadRow.id == upload, UploadRow.owner_user_id == fresh.user_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        log.info(
            "uploads.door_refused",
            why="no such upload",
            upload=str(upload),
            user_id=fresh.user_id,
        )
        raise Forbidden(DOOR_REFUSED)
    if row.status != UploadStatus.WAITING:
        log.info(
            "uploads.door_refused",
            why=f"status {row.status}",
            upload=str(upload),
            user_id=fresh.user_id,
        )
        raise Forbidden(DOOR_REFUSED)
    if length != row.size:
        log.info(
            "uploads.door_refused",
            why="length differs from the slot",
            upload=str(upload),
            length=length,
            declared=row.size,
            user_id=fresh.user_id,
        )
        raise Forbidden(DOOR_REFUSED)
    if row.expires_at <= ctx.now:
        # A row lives two days and is cleared at its owner's next slot, so one
        # can outlive its lifetime by a while; the door is where that stops.
        log.info("uploads.door_refused", why="expired", upload=str(upload), user_id=fresh.user_id)
        raise Forbidden(DOOR_REFUSED)
    try:
        place = await _place_of(ctx, row, fresh.user_id)
    except NotFound:
        log.info(
            "uploads.door_refused", why="in no entrant", upload=str(upload), user_id=fresh.user_id
        )
        raise Forbidden(DOOR_REFUSED) from None
    as_ = AsUser(fresh.user_id, await sessions.credential_for(ctx, session.id))
    answer = ctx.adapters.uploads.door(place, as_=as_, digest=row.digest, size=row.size)
    log.info("uploads.door_opened", upload=str(upload), size=row.size, user_id=fresh.user_id)
    return answer


async def holds(ctx: Context, place: UploadPlace, as_: AsUser, row: UploadRow) -> bool:
    """A failure of the git host is told apart from a plain no."""
    return await _holds(ctx, place, as_, row.digest, row.size, upload=str(row.id))


async def _holds(
    ctx: Context, place: UploadPlace, as_: AsUser, digest: str, size: int, **logged: str
) -> bool:
    try:
        return await ctx.adapters.uploads.holds(place, as_=as_, digest=digest, size=size)
    except PortError as exc:
        raise forgejo_failure(exc, "uploads.verify_failed", **logged) from None


async def _mine(ctx: Context, user_id: int, task: TaskId, upload: uuid.UUID) -> UploadRow | None:
    """Held until the unit of work ends."""
    return (
        await ctx.db.execute(
            select(UploadRow)
            .where(
                UploadRow.id == upload,
                UploadRow.owner_user_id == user_id,
                UploadRow.task_id == task,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def owned(
    ctx: Context, user_id: int, task: TaskId, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, UploadRow]:
    """Held until the unit of work ends. Read `OWNED_AT_ONCE` at a time, so
    a submit naming more ids than Postgres takes parameters in one statement
    is answered rather than failing.
    """
    found: dict[uuid.UUID, UploadRow] = {}
    wanted = sorted(set(ids))
    for start in range(0, len(wanted), OWNED_AT_ONCE):
        rows = (
            await ctx.db.execute(
                select(UploadRow)
                .where(
                    UploadRow.id.in_(wanted[start : start + OWNED_AT_ONCE]),
                    UploadRow.owner_user_id == user_id,
                    UploadRow.task_id == task,
                    UploadRow.purpose == UploadPurpose.SUBMISSION,
                )
                .order_by(UploadRow.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
        found.update((row.id, row) for row in rows)
    return found


OWNED_AT_ONCE = 10_000
"""How many upload ids one read names, well under the 65,535 parameters
Postgres takes in one statement."""


def forgejo_failure(exc: PortError, event: str, **fields: str) -> PortError:
    """What the git host said goes to the log as `event`. A refusal, or a place
    that is not there, is kept apart from a failure: telling the person the
    store did not answer would send them round a retry that can never come right.
    """
    log.warning(event, error=type(exc).__name__, detail=exc.detail, **fields)
    if isinstance(exc, Forbidden | Rejected):
        return Forbidden(FORGEJO_REFUSED)
    if isinstance(exc, NotFound):
        return NotFound(NO_SUCH_PLACE)
    return Unavailable(FORGEJO_UNAVAILABLE)


def view(row: UploadRow) -> Upload:
    return Upload(
        id=row.id,
        task=TaskId(row.task_id or ""),
        input=row.input_id or "",
        filename=row.filename,
        content_type=row.content_type,
        size=row.size,
        sha256=row.digest,
        status=row.status,
    )


async def _record(
    ctx: Context,
    *,
    already: bool,
    user_id: int,
    task: TaskId,
    input_id: str,
    filename: str,
    content_type: str | None,
    size: int,
    digest: str,
) -> Slot:
    """A place that holds the object `already` needs no upload, and the row
    is written checked.
    """
    upload = new_id()
    row = UploadRow(
        id=upload,
        owner_user_id=user_id,
        purpose=UploadPurpose.SUBMISSION,
        task_id=task,
        input_id=input_id,
        filename=filename,
        content_type=content_type,
        size=size,
        digest=digest,
        status=UploadStatus.WAITING,
        expires_at=ctx.now + rules.LIFETIME,
    )
    if already:
        row.status = UploadStatus.VERIFIED
    ctx.db.add(row)
    await ctx.db.flush()
    log.info(
        "uploads.slot",
        upload=str(upload),
        task=task,
        input=input_id,
        size=size,
        ready=already,
        user_id=user_id,
    )
    return Slot(
        id=upload,
        url=None if already else door_url(upload),
        expires_at=row.expires_at,
        ready=already,
    )


async def _place_of(ctx: Context, row: UploadRow, user_id: int) -> UploadPlace:
    """An organiser's file is stored whole before its row is written, so it
    never waits. `NotFound` for a person in no entrant now.
    """
    task = TaskId(row.task_id or "")
    return SubmissionPlace(await submitters.place_of(ctx, task, user_id), task)


async def clear_expired(ctx: Context, user_id: int, purpose: UploadPurpose) -> None:
    """Their bytes are the git host's to collect once no commit names them, which
    only Forgejo's `[cron.gc_lfs]` does.

    One kind at a time: asking for a slot to submit with must not clear a
    file the same person uploaded into a task as an organiser and has not
    saved yet, and starting a task's file must not clear a workflow's.
    """
    expired = (
        await ctx.db.execute(
            select(UploadRow)
            .where(
                UploadRow.owner_user_id == user_id,
                UploadRow.purpose == purpose,
                UploadRow.expires_at <= ctx.now,
                UploadRow.status != UploadStatus.CONSUMED,
            )
            .with_for_update(skip_locked=True)
        )
    ).scalars()
    for row in list(expired):
        await ctx.db.delete(row)
    await ctx.db.flush()


async def _asked_before(
    ctx: Context,
    user_id: int,
    task: TaskId,
    *,
    since: tuple[datetime, uuid.UUID] | None = None,
) -> bool:
    """Whether the place they now upload into is made already with them on
    it. Read without a lock: the answer only saves a call to the git host, and a
    place made twice is made once.
    """
    query = select(UploadRow.id).where(
        UploadRow.owner_user_id == user_id,
        UploadRow.task_id == task,
        UploadRow.purpose == UploadPurpose.SUBMISSION,
    )
    if since is not None:
        # A slot is kept at `expires_at` less `LIFETIME`, by the package's
        # clock, as the joining is, and ids break a tie in the order the
        # rows were made; never the database's clock, which can step back.
        joined, member = since
        query = query.where(
            tuple_(UploadRow.expires_at, UploadRow.id) > tuple_(joined + rules.LIFETIME, member)
        )
    found = await ctx.db.scalar(query.limit(1))
    return found is not None


async def _refuse_open(
    ctx: Context,
    user_id: int,
    task: TaskId,
    size: int,
    most_bytes: int,
) -> None:
    """Holds the next slot off until this unit of work ends. Only uploads
    to submit are counted: a person who is also an organiser is not refused
    one because of files they sent into the task.
    """
    await locks.hold(ctx, locks.Lock.UPLOADS, f"{user_id}|{task}|{UploadPurpose.SUBMISSION}")
    count, summed = (
        await ctx.db.execute(
            select(
                func.count().filter(UploadRow.status.in_(rules.OPEN)),
                func.coalesce(func.sum(UploadRow.size).filter(UploadRow.status.in_(rules.OPEN)), 0),
            ).where(
                UploadRow.owner_user_id == user_id,
                UploadRow.task_id == task,
                UploadRow.purpose == UploadPurpose.SUBMISSION,
            )
        )
    ).one()
    declared = int(summed)
    if count >= rules.OPEN_MAX or declared + size > most_bytes:
        log.info(
            "uploads.limit",
            task=task,
            count=count,
            declared=declared,
            size=size,
            user_id=user_id,
        )
        raise UploadLimit(
            "You have as many uploads waiting for this task as you can have before submitting "
            f"them: {rules.OPEN_MAX} files, or {size_in_words(most_bytes)} in all. Submit "
            "them, or wait: each is cleared two days after it was made.",
            limit=rules.OPEN_MAX,
            bytes=most_bytes,
        )


def _part_limit(entry: Field, part: int | None) -> int:
    """Without a part, the largest part's size."""
    if part is None:
        return entry.max_size
    if entry.parts is None or not 1 <= part <= len(entry.parts):
        message = f"There is no part {part} of {entry.label}."
        raise InvalidInputs(message, errors=[{"input": entry.id, "message": message}])
    return entry.parts[part - 1].max_size


def _allowance(entry: Field) -> int:
    if entry.parts:
        return sum(part.max_size for part in entry.parts)
    return entry.max_size


def _file_input(declared: Sequence[Field], input: str) -> Field:
    for entry in declared:
        if entry.id == input and entry.files:
            return entry
    raise InvalidInputs(
        "This task has no file input by that name.",
        errors=[{"input": input, "message": "This task has no file input by that name."}],
    )


def _refuse_file(
    entry: Field,
    filename: str,
    size: int,
    digest: str,
    content_type: str | None,
) -> None:
    problem = path_problem(entry, filename)
    problem = problem or rules.size_problem(size, empty=True) or rules.digest_problem(digest)
    if problem is None and content_type is not None and len(content_type) > rules.CONTENT_TYPE_MAX:
        problem = rules.UNREADABLE_FILE
    if problem is not None:
        raise InvalidInputs(problem, errors=[{"input": entry.id, "message": problem}])


async def workflow_uploads(
    ctx: Context, user_id: int, workflow: WorkflowId, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, UploadRow]:
    if not ids:
        return {}
    rows = (
        await ctx.db.execute(
            select(UploadRow)
            .where(
                UploadRow.id.in_(list(ids)),
                UploadRow.owner_user_id == user_id,
                UploadRow.workflow_id == workflow,
                UploadRow.purpose == UploadPurpose.WORKFLOW_FILE,
            )
            .order_by(UploadRow.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return {row.id: row for row in rows}

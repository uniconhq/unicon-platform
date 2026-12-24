"""A contestant's uploads becoming a submission. `submit`
checks everything before anything is written, and stops at the first refusal.

A submit carries an idempotency key the browser made once. The same key sent
again returns the submission it made and creates nothing, even when that one
was named at Forgejo and never stored (`recovering`).

What the store or Forgejo says when it fails goes to the log, and the
contestant is told only, in fixed words, that it did not answer or refused.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from sqlalchemy import func, select

from unicon.db.tables import Submission as SubmissionRow
from unicon.db.tables import Upload as UploadRow
from unicon.domain import release as release_rules
from unicon.domain import submissions as rules
from unicon.domain.errors import (
    Conflict,
    Forbidden,
    InvalidIdempotencyKey,
    NotFound,
    PortError,
    RateLimited,
    SubmissionLimit,
    SubmissionUnanswered,
    TaskClosed,
    TooLarge,
    Unavailable,
    UploadNotReady,
    UploadNotYours,
)
from unicon.domain.grading import Place
from unicon.domain.identity import AsUser
from unicon.domain.ids import TaskId, WorkspaceId
from unicon.domain.submissions import Field, Note, Submitted, SubmittedInput, UploadedFile
from unicon.domain.uploads import LIFETIME, UploadPurpose, UploadStatus, pointer_text
from unicon.domain.yaml_models import size_in_words
from unicon.log import get_logger
from unicon.port.uploads import SubmissionPlace
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import grading, locks, release, sessions, uploads
from unicon.services.contestants import submitters
from unicon.services.contestants.submitters import Person
from unicon.services.publications import contestant_view
from unicon.services.release import SeenTask
from unicon.services.submissions.reading import (
    Reading,
    Submission,
    forgejo_failure,
    read_one,
    submission_of,
)
from unicon.services.submissions.recovering import listed, recover, store
from unicon.services.turns import Turns

log = get_logger(__name__)

UNANSWERED = (
    "The server did not answer, so this may have been submitted all the same. Submit it again "
    "without changing it to find out: it never counts twice."
)

SUBMITS_AT_ONCE = 12
"""How many submits hold a connection at once in a process, for the half a
second or more each waits on Forgejo. The rest wait their turn with none, so
a burst at the close leaves the other pages connections."""

HELD_AGAIN = 0.5
"""How many seconds a submit whose task a save or a regrade holds waits, with
no turn, before it looks again."""

_turn = Turns(SUBMITS_AT_ONCE)


class _PlaceClosed(Exception):
    """Forgejo does not take this person at their own place to submit, or has
    no such place. It answers either in both ways: a file check by someone off
    the place is refused, and their commit is told there is no such place."""


@action
async def submit(
    ctx: Context,
    seen: SeenTask,
    inputs: Mapping[str, SubmittedInput],
    *,
    idempotency_key: str,
    arrived: datetime | None = None,
) -> Submission:
    """`arrived` is when the route received it (`submitters.arrival`)."""
    # The task is open by when the submit arrived (`_settled`), which is also
    # its time, not by when the holds below let it through, seconds later.
    arrived = submitters.arrival(ctx, arrived)
    if not rules.key_is_valid(idempotency_key):
        raise InvalidIdempotencyKey(
            "This submission could not be sent as it was. Reload the page and submit again."
        )
    reopened = False
    while True:
        person = await submitters.person(ctx, seen)
        if not _uploads_of(inputs):
            await _open_first_place(ctx, person, arrived)
        # The credential and the uploads are read before the holds, which keep a
        # connection each, so a burst at the deadline does not hold them for
        # those reads; what the database says is read again under them.
        await ctx.let_go()
        user = AsUser(person.session.user_id, await sessions.credential_for(ctx, person.session.id))
        try:
            kept = await _kept(ctx, person, user, inputs)
            await ctx.let_go()
            async with _let_in(ctx, seen.task):
                made = await _held(ctx, seen, person, user, inputs, kept, idempotency_key, arrived)
        except _PlaceClosed as exc:
            if reopened:
                raise Forbidden(
                    "Your place to submit this task does not take your submissions. "
                    "Tell the organisers."
                ) from exc
            # A change to the team that stopped halfway took this member's
            # access at Forgejo and changed nothing here, or a removal of the
            # task that failed took the place.
            reopened = True
            await ctx.db.commit()
            await submitters.open_place(ctx, person)
            continue
        if made is not None:
            return made


@asynccontextmanager
async def _let_in(ctx: Context, task: TaskId) -> AsyncIterator[None]:
    """A turn with the task held. A save of the task waits for this submit, or
    this submit reads what the save published, so a grading change's regrade
    never misses it. While a save holds the task, the turn is another's.
    """
    while True:
        async with _turn():
            if await locks.hold_task_now(ctx, task):
                yield
                return
            await ctx.db.commit()
        await asyncio.sleep(HELD_AGAIN)


async def _held(
    ctx: Context,
    seen: SeenTask,
    person: Person,
    user: AsUser,
    inputs: Mapping[str, SubmittedInput],
    kept: frozenset[uuid.UUID],
    idempotency_key: str,
    arrived: datetime,
) -> Submission | None:
    """The submission, made or found with the task held; none when the
    submit starts over."""
    task = seen.task
    person = await _as_published(ctx, seen, person)
    workspace = person.workspace
    if workspace is not None:
        await locks.hold_submits(ctx, workspace, task)
        person = await submitters.hold_standing(ctx, person)
        again = await _repeated(ctx, person, workspace, idempotency_key)
        if again is not None:
            return again
        # Listed under the hold, so one an earlier submit named and never
        # stored is found, this very one sent again among them, and is never
        # made twice.
        if (await recover(ctx, task, workspace, await listed(ctx, workspace, task))).stored:
            # Kept whatever this submit is then told. The commit lets the
            # holds go.
            await ctx.db.commit()
            return None
    _, workspace = submitters.refuse(person, at=await _settled(ctx, person, inputs, arrived))
    await _refuse_limits(ctx, person, workspace, arrived)
    chosen = await _chosen(ctx, person, inputs, arrived)
    form = await contestant_view.form(ctx, person.published)
    uploaded = {
        row.id: UploadedFile(
            upload=row.id, input=row.input_id or "", filename=row.filename, size=row.size
        )
        for row in chosen.values()
    }
    layout = rules.lay_out_runs(form.fields, form.parts, inputs, uploaded)
    files = {rules.SUBMISSION_FILE: layout.document}
    for path, upload in layout.files.items():
        files[path] = _pointer(chosen[upload], kept)
    counts_at = min(arrived, submitters.close(person))
    note = Note(idempotency_key, counts_at, person.session.user_id, tuple(chosen))
    highest = await ctx.db.scalar(
        select(func.max(SubmissionRow.number)).where(
            SubmissionRow.workspace_id == workspace, SubmissionRow.task_id == task
        )
    )
    made = await _record(ctx, user, workspace, task, files, note, after=highest or 0)
    row = await store(ctx, task, workspace, person.published.publication.id, made)
    log.info(
        "submissions.submitted",
        task=task,
        number=row.number,
        user_id=person.session.user_id,
    )
    return await submission_of(ctx, Reading.of(person, workspace), row)


async def _settled(
    ctx: Context, person: Person, inputs: Mapping[str, SubmittedInput], arrived: datetime
) -> datetime:
    """The moment the task must have been open at: when the submit arrived, or,
    for one that came within `FILES_ARRIVE` after the close and types nothing,
    when the last of its files was asked for, which fixed each by its SHA-256.
    Such a submission's time is the close itself."""
    named = set(_uploads_of(inputs))
    if not named or person.settings.entry(person.published.name) is None:
        return arrived
    after = arrived - submitters.close(person)
    if not timedelta(0) <= after <= release_rules.FILES_ARRIVE:
        return arrived
    form = await contestant_view.form(ctx, person.published)
    rows = await uploads.owned(ctx, person.session.user_id, person.task, named)
    if rules.types_something(form.fields, inputs) or len(rows) < len(named):
        return arrived
    return max(row.expires_at for row in rows.values()) - LIFETIME


async def _open_first_place(ctx: Context, person: Person, arrived: datetime) -> None:
    """Make the place of a first submission that names no upload; an upload's
    slot makes it otherwise. It is made before the holds, since making it
    takes Forgejo seconds, and so by the rules the submit is checked against
    after them. One that Forgejo already holds a submission of is left for
    those holds to recover, whatever the rules say by now.
    """
    if person.workspace is None:
        return
    stored = await ctx.db.scalar(
        select(SubmissionRow.id)
        .where(SubmissionRow.workspace_id == person.workspace, SubmissionRow.task_id == person.task)
        .limit(1)
    )
    if stored is not None:
        return
    await ctx.let_go()
    if not await listed(ctx, person.workspace, person.task):
        submitters.refuse(person, at=arrived)
        await submitters.open_place(ctx, person)


async def _repeated(
    ctx: Context, person: Person, workspace: WorkspaceId, key: str
) -> Submission | None:
    number = await ctx.db.scalar(
        select(SubmissionRow.number).where(
            SubmissionRow.workspace_id == workspace,
            SubmissionRow.task_id == person.task,
            SubmissionRow.idempotency_key == key,
        )
    )
    if number is None:
        return None
    log.info("submissions.repeated", task=person.task, number=number)
    return await read_one(ctx, Reading.of(person, workspace), number)


async def _refuse_limits(
    ctx: Context, person: Person, workspace: WorkspaceId, arrived: datetime
) -> None:
    """By `submissions.max`, which leaves out a submission with no result
    whose latest attempt is cancelled, over the limit or delayed
    (`grading.place_of`), and by `submissions.rate`, which counts each. After
    the close one is taken, whichever member sends it: with results shown, a
    second could be chosen by the first's."""
    caps = person.published.definition.submissions
    earlier = await grading.submissions_of(
        ctx,
        SubmissionRow.workspace_id == workspace,
        SubmissionRow.task_id == person.task,
        results=False,
    )
    closed = submitters.close(person)
    if arrived >= closed and any(each.submitted_at >= closed for each in earlier):
        raise TaskClosed(
            f"This task closed for you on {release_rules.in_words(closed)}, and a submission of "
            "yours came in after that already, so it takes no more from you.",
            reason=release_rules.Closed.CLOSED.value,
        )
    if sum(grading.place_of(each) is Place.HOLDS for each in earlier) >= caps.max:
        raise SubmissionLimit(
            f"You have made all {caps.max} submissions this task allows.", limit=caps.max
        )
    rate = caps.rate
    recent = sorted(
        each.submitted_at for each in earlier if each.submitted_at > arrived - rate.window
    )
    if len(recent) >= rate.count:
        retry_at = recent[len(recent) - rate.count] + rate.window
        raise RateLimited(
            f"This task takes {rate.count} {'submission' if rate.count == 1 else 'submissions'} "
            f"every {rate.per} seconds. Wait a moment, then submit again.",
            rate=f"{rate.count} per {rate.per}s",
            retry_at=retry_at.isoformat(),
        )


async def _chosen(
    ctx: Context, person: Person, inputs: Mapping[str, SubmittedInput], arrived: datetime
) -> dict[uuid.UUID, UploadRow]:
    """Held until the unit of work ends."""
    named = _uploads_of(inputs)
    rows = await uploads.owned(ctx, person.session.user_id, person.task, set(named))
    foreign = sorted({str(upload) for upload in named if upload not in rows})
    if foreign:
        raise UploadNotYours(
            "A file in this submission is not one you uploaded for this task. Upload it again.",
            uploads=foreign,
        )
    unready = sorted(
        str(row.id)
        for row in rows.values()
        if row.status != UploadStatus.VERIFIED or row.expires_at <= arrived
    )
    if unready:
        raise UploadNotReady(
            "A file in this submission has not finished uploading, or was submitted already. "
            "Upload it again.",
            uploads=unready,
        )
    form = await contestant_view.form(ctx, person.published)
    declared = {entry.id: entry for entry in form.fields}
    part_of = {
        upload: (name, number)
        for name, given in inputs.items()
        for number, part in given.parts.items()
        for upload in part.uploads
    }
    for row in sorted(rows.values(), key=lambda row: str(row.id)):
        entry = declared.get(row.input_id or "")
        if entry is None:
            continue
        number = part_of.get(row.id, (None, None))[1]
        limit = _part_limit(entry, number)
        if row.size > limit:
            which = f"{entry.label} part {number}" if number is not None else entry.label
            raise TooLarge(
                f"A file for {which} is larger than the {size_in_words(limit)} allowed. "
                "Choose a smaller file.",
                limit=limit,
                input=entry.id,
                part=number,
            )
    return rows


def _part_limit(entry: Field, part: int | None) -> int:
    """The largest part's size when the submit does not say which."""
    if part is not None and entry.parts is not None and 1 <= part <= len(entry.parts):
        return entry.parts[part - 1].max_size
    return entry.max_size


def _uploads_of(inputs: Mapping[str, SubmittedInput]) -> list[uuid.UUID]:
    return [
        upload
        for given in inputs.values()
        for each in (given, *given.parts.values())
        for upload in each.uploads
    ]


async def _kept(
    ctx: Context, person: Person, as_: AsUser, inputs: Mapping[str, SubmittedInput]
) -> frozenset[uuid.UUID]:
    """The uploads whose objects the contestant's place still holds, asked
    before the holds, so a submission never commits a pointer to bytes that
    are not there. `_PlaceClosed` when Forgejo does not say.
    """
    if person.workspace is None:
        return frozenset()
    named = sorted(set(_uploads_of(inputs)))
    rows: list[UploadRow] = []
    for start in range(0, len(named), uploads.OWNED_AT_ONCE):
        rows += (
            await ctx.db.execute(
                select(UploadRow).where(
                    UploadRow.id.in_(named[start : start + uploads.OWNED_AT_ONCE]),
                    UploadRow.owner_user_id == person.session.user_id,
                    UploadRow.task_id == person.task,
                    UploadRow.purpose == UploadPurpose.SUBMISSION,
                )
            )
        ).scalars()
    await ctx.let_go()
    place = SubmissionPlace(person.workspace, person.task)
    try:
        return frozenset([row.id for row in rows if await uploads.holds(ctx, place, as_, row)])
    except (Forbidden, NotFound) as exc:
        raise _PlaceClosed from exc


def _pointer(row: UploadRow, kept: frozenset[uuid.UUID]) -> bytes:
    if row.id not in kept:
        log.warning("submissions.upload_gone", upload=str(row.id))
        raise UploadNotReady(
            "A file you uploaded is no longer kept. Upload it again.", uploads=[str(row.id)]
        )
    return pointer_text(row.digest, row.size)


async def _as_published(ctx: Context, seen: SeenTask, person: Person) -> Person:
    """The person read again when a save published the task after they were
    read; the rest is read again only when the latest publication is another.
    """
    publications = await contestant_view.live(ctx, person.task)
    if publications and publications[-1].id == person.published.publication.id:
        return person
    return await submitters.person(
        ctx, await release.seen_task(ctx, seen.session, person.task, release_rules.reached)
    )


async def _record(
    ctx: Context,
    user: AsUser,
    workspace: WorkspaceId,
    task: TaskId,
    files: dict[str, bytes],
    note: Note,
    *,
    after: int,
) -> Submitted:
    """`after` is the highest number stored, which Forgejo may no longer hold
    once an older copy of it is restored. `_PlaceClosed` when Forgejo
    refused the commit, so no submission was made."""
    try:
        return await ctx.adapters.workspaces.record_submission(
            user, workspace, task, files, note, after=after
        )
    except (Forbidden, NotFound) as exc:
        log.warning("submissions.refused_at_forgejo", task=task, detail=exc.detail)
        raise _PlaceClosed from exc
    except Conflict as exc:
        log.warning("submissions.numbering_failed", task=task, detail=exc.detail)
        raise Conflict(
            "Other submissions were being made at the same moment. Submit again."
        ) from exc
    except PortError as exc:
        failure = forgejo_failure(exc, "submissions.record_failed", task=task)
        if isinstance(failure, Unavailable):
            failure = SubmissionUnanswered(UNANSWERED)
        raise failure from None

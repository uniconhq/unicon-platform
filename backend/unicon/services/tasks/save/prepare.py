"""Preparing the packages a task asks for, after its save has answered. Once
they are stored the save runs again, and publishes. A task has one preparation
at most, its latest save's.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from unicon.db.tables import EnvironmentPreparation
from unicon.domain.environment import Asked, EnvironmentLock, PackagesRefused, PreparationStatus
from unicon.domain.errors import ConfirmationRequired, PortError, Rejected, TooLarge
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId, VersionId
from unicon.domain.roles import Role, task_scope
from unicon.domain.yaml_models import InvalidDefinition, Problem
from unicon.log import get_logger
from unicon.port.packages import Missing, PreparedEnvironment
from unicon.port.uploads import PackagePlace
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services.access import Organiser, require
from unicon.services.tasks.save.records import Draft, Preparing, Published

log = get_logger(__name__)

LIMIT = timedelta(minutes=15)
ENVIRONMENT_MAX = 2 * 1024**3
GPU_ENVIRONMENT_MAX = 8 * 1024**3
"""CUDA's packages are larger."""
INTERRUPTED = "Preparing the packages was interrupted; save again"
FAILED = "Preparing the packages failed; save again"
ASKS_AGAIN = (
    "What this save must ask you changed while its packages were prepared, as when contestants "
    "are shown more. Save again to confirm it."
)
AT_ONCE = 2
RECORD_AGAIN = (1.0, 5.0, 30.0)
"""The seconds before each further try at recording a refusal."""
ROOM = asyncio.Semaphore(AT_ONCE)
"""The process's preparations downloading and storing at once; the rest wait."""
STORING = asyncio.Lock()
"""Held by the one preparation that stores: Forgejo refuses two uploads of one
piece at once, and may then hold neither. The next finds the piece there."""


class Replaced(Exception):
    """A later save took the preparation away while it ran."""


@dataclass(frozen=True, slots=True)
class Preparation:
    """`errors` are the problems behind `reason` that have a place in the
    task."""

    id: uuid.UUID
    status: PreparationStatus
    reason: str | None
    errors: tuple[Problem, ...]
    result: dict[str, object] | None


@dataclass(frozen=True, slots=True)
class Prepared:
    """What the save runs again with once `lock` is stored. `version` is what
    it wrote the first time."""

    id: uuid.UUID
    version: VersionId
    lock: EnvironmentLock


@action
async def interrupt(ctx: Context) -> None:
    """Called as the backend starts, when no process is preparing: every
    preparation still `preparing` was cut short when the last one stopped.
    """
    await ctx.db.execute(
        update(EnvironmentPreparation)
        .where(EnvironmentPreparation.status == "preparing")
        .values(status="refused", reason=INTERRUPTED)
    )


async def forget(ctx: Context, task: TaskId) -> None:
    """Called by a save, which makes the last one's preparation stop."""
    await ctx.db.execute(
        delete(EnvironmentPreparation).where(EnvironmentPreparation.task_id == str(task))
    )


async def waited_for(ctx: Context, preparation: uuid.UUID) -> bool:
    """Whether no later save took it away. Held to under the task's hold."""
    found = await ctx.db.scalar(
        select(EnvironmentPreparation.id).where(EnvironmentPreparation.id == preparation)
    )
    return found is not None


@action
async def read(ctx: Context, organiser: Organiser, task: TaskId) -> Preparation | None:
    """The one the task's latest save started, none when it started none.
    Needs the manager role at the task."""
    require(organiser, task_scope(task), Role.MANAGER)
    row = await ctx.db.scalar(
        select(EnvironmentPreparation).where(EnvironmentPreparation.task_id == str(task))
    )
    if row is None:
        return None
    errors = tuple(
        Problem(path=tuple(each["path"]), message=each["message"]) for each in row.errors
    )
    return Preparation(row.id, row.status, row.reason, errors, row.result)


async def start(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    version: VersionId,
    asked: Asked,
    save_again: Callable[[Context, Prepared], Awaitable[Published | Draft | Preparing]],
    *,
    previous: EnvironmentLock | None = None,
    cuda: int | None,
) -> Preparing:
    """`previous` is a lock whose packages are taken as they are when they
    are asked for the same way."""
    row = EnvironmentPreparation(task_id=str(task), status="preparing")
    ctx.db.add(row)
    await ctx.db.flush()
    identity = row.id

    async def later(later: Context) -> None:
        reason = FAILED
        errors: Sequence[Problem] = ()

        async def settle(after: Context) -> None:
            await _refuse(after, identity, reason, errors)

        # On a unit of work of its own, since the database may drop out of
        # this one at any point, its commit included.
        later.after_end(settle)
        try:
            lock = await _prepare(later, identity, asked, previous, cuda)
            if not await later.adapters.content.may_write(task, organiser.user.id):
                raise Rejected("You no longer have permission to write this task.")
            await _record(
                later, identity, await save_again(later, Prepared(identity, version, lock))
            )
        except Replaced:
            return
        except asyncio.CancelledError:
            # The next start of the backend records it (`interrupt`).
            log.warning("preparations.cancelled", task=task, preparation=identity)
            raise
        except (
            PortError,
            TooLarge,
            TimeoutError,
            ConfirmationRequired,
            InvalidDefinition,
        ) as error:
            log.info(
                "preparations.refused",
                task=task,
                preparation=identity,
                error=type(error).__name__,
            )
            reason = _said(error)
            if isinstance(error, PackagesRefused):
                errors = error.problems
            elif isinstance(error, InvalidDefinition):
                errors = error.errors
            await later.db.rollback()
        except Exception:
            log.exception("preparations.failed", task=task, preparation=identity)
            await later.db.rollback()

    ctx.in_background(later)
    return Preparing(identity, version)


async def _prepare(
    ctx: Context,
    identity: uuid.UUID,
    asked: Asked,
    previous: EnvironmentLock | None,
    cuda: int | None,
) -> EnvironmentLock:
    """Resolve, download and store them. Only this is limited in time: a limit
    firing once Forgejo holds the publication, before the commit, would leave
    it without its pipeline and regrade rows."""

    async def proceed() -> None:
        # Committed, so no connection is held between downloads.
        wanted = await waited_for(ctx, identity)
        await ctx.db.commit()
        if not wanted:
            raise Replaced

    async def missing(pieces: Mapping[str, int]) -> set[str]:
        return await ctx.adapters.uploads.missing(PackagePlace(), as_=PLATFORM, objects=pieces)

    if previous is not None and await missing(previous.pieces()):
        previous = None
    cap = GPU_ENVIRONMENT_MAX if cuda else ENVIRONMENT_MAX
    async with (
        ROOM,
        asyncio.timeout(LIMIT.total_seconds()),
        ctx.adapters.packages.prepare(
            asked, cap=cap, missing=missing, previous=previous, proceed=proceed, cuda=cuda
        ) as prepared,
    ):
        async with STORING:
            await _store(ctx, prepared, missing, proceed)
        return prepared.lock


async def _store(
    ctx: Context,
    prepared: PreparedEnvironment,
    missing: Missing,
    proceed: Callable[[], Awaitable[None]],
) -> None:
    pieces = prepared.lock.pieces()
    for digest in sorted(await missing(pieces) & prepared.files.keys()):
        await proceed()
        path = prepared.files[digest]
        await ctx.adapters.uploads.store(
            PackagePlace(),
            as_=PLATFORM,
            digest=digest,
            size=path.stat().st_size,
            content=_chunks(path),
        )
    await ctx.adapters.uploads.name_packages(pieces)
    # Asked again once they are named, when Forgejo no longer removes one.
    if await missing(pieces):
        raise Rejected("A package was not held by the large-file store.")


async def _record(ctx: Context, identity: uuid.UUID, saved: Published | Draft | Preparing) -> None:
    await ctx.db.execute(
        update(EnvironmentPreparation)
        .where(EnvironmentPreparation.id == identity)
        .values(status="ready", result=json.loads(json.dumps(asdict(saved), default=str)))
    )


def _said(error: Exception) -> str:
    if isinstance(error, TimeoutError):
        return "Preparing the packages took longer than 15 minutes"
    if isinstance(error, ConfirmationRequired):
        return ASKS_AGAIN
    return str(error)[:4000]


async def _refuse(
    ctx: Context, identity: uuid.UUID, reason: str, errors: Sequence[Problem]
) -> None:
    """Nothing changes for a preparation that ended some other way. One whose
    refusal is never recorded is interrupted at the next start.
    """
    refused = (
        update(EnvironmentPreparation)
        .where(EnvironmentPreparation.id == identity, EnvironmentPreparation.status == "preparing")
        .values(status="refused", reason=reason, errors=errors)
    )
    for wait in RECORD_AGAIN:
        try:
            await ctx.db.execute(refused)
            await ctx.db.commit()
            return
        except SQLAlchemyError as error:
            log.warning("preparations.unrecorded", preparation=identity, error=type(error).__name__)
            await ctx.db.rollback()
            await asyncio.sleep(wait)
    await ctx.db.execute(refused)


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as stream:
        while chunk := await asyncio.to_thread(stream.read, 1024 * 1024):
            yield chunk

"""Sessions: the only place the `sessions` table is read or written and the
only place a credential is decrypted. Writes that must land whatever the
request does run after its unit of work ends, so they never wait on the pool
while the request holds a connection from it.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from ipaddress import IPv4Address, IPv6Address
from typing import Any

from sqlalchemy import CursorResult, Row, Update, delete, func, select, update

from unicon.db.tables import Session as SessionRow
from unicon.domain.client_address import client_address
from unicon.domain.errors import (
    Forbidden,
    NotFound,
    SessionExpired,
    Unauthenticated,
    Unavailable,
)
from unicon.domain.identity import Credential, User
from unicon.domain.sessions import Session, SessionTimes, is_expired, needs_touch, refresh_due
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import ActionSetup, Context, Work
from unicon.services import credentials
from unicon.services.credentials import CannotDecrypt
from unicon.settings import Settings

log = get_logger(__name__)

NO_CREDENTIAL = b""


@dataclass(frozen=True, slots=True)
class SessionInfo:
    """One row as the account page lists it."""

    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    ip: IPv4Address | IPv6Address | None
    user_agent: str | None
    current: bool


@dataclass(frozen=True, slots=True)
class _Stored:
    credential: bytes
    expires_at: datetime


async def create(
    ctx: Context, *, user: User, credential: Credential, ip: str | None, user_agent: str | None
) -> Session:
    """Every sign-in sweeps the rows that ended long ago, so the table stays small."""
    await sweep(ctx)
    now = ctx.now
    row = SessionRow(
        user_id=user.id,
        username=user.username,
        credential=credentials.encrypt(credential, ctx.settings),
        credential_expires_at=credential.expires_at,
        created_at=now,
        expires_at=now + ctx.settings.session_hard_ttl,
        last_seen_at=now,
        ip=client_address(ip),
        user_agent=user_agent,
    )
    ctx.db.add(row)
    await ctx.db.flush()
    session = _session(row)
    ctx.db.expunge(row)
    return session


async def authenticate(ctx: Context, session_id: uuid.UUID) -> Session:
    session, _ = await check(ctx, session_id)
    return session


async def check(ctx: Context, session_id: uuid.UUID, *, touch: bool = True) -> tuple[Session, bool]:
    """`authenticate`, and whether `keep_fresh` should refresh the
    credential. With `touch` off, a check made on the person's behalf, such
    as a live stream's, never keeps an idle session alive.
    """
    now = ctx.now
    row = (
        await ctx.db.execute(
            _columns()
            .add_columns(SessionRow.credential_expires_at)
            .where(SessionRow.id == session_id)
        )
    ).one_or_none()
    if row is None:
        raise Unauthenticated("You are not signed in. Sign in to continue.")
    if is_expired(_times(row), now, ctx.settings.session_idle_ttl):
        raise SessionExpired("Your session has ended. Sign in again.")
    if touch and needs_touch(row.last_seen_at, now):
        ctx.after_end(_touch(session_id, now))
    return _session(row), refresh_due(row.credential_expires_at, now)


def _touch(session_id: uuid.UUID, now: datetime) -> Work:
    async def touch(after: Context) -> None:
        await after.db.execute(
            update(SessionRow).where(SessionRow.id == session_id).values(last_seen_at=now)
        )

    return touch


async def credential_for(ctx: Context, session_id: uuid.UUID) -> Credential:
    """`keep_fresh` has already refreshed one close to expiry. One expired
    all the same, because the host did not answer that refresh, is
    `Unavailable`: the session is not to blame.
    """
    stored = await _stored(ctx, session_id)
    if stored.expires_at <= ctx.now:
        raise Unavailable("The server did not answer. Try again in a moment.")
    return _decrypt(stored.credential, ctx.settings)


async def keep_fresh(setup: ActionSetup, session_id: uuid.UUID) -> None:
    """Runs before the request's own unit of work opens, so nothing is held
    while the host is called; the new value is written only if the stored
    one is still the one read. A refusal because another process already
    used the stored value is not a dead session. One the host does not
    answer leaves the credential, still good for the margin `refresh_due`
    keeps.
    """
    async with setup.refresh_lock(session_id):
        stored = await _read(setup, session_id)
        if not refresh_due(stored.expires_at, setup.clock.now()):
            return
        try:
            issued = await setup.adapters.identity.refresh_credential(
                _decrypt(stored.credential, setup.settings)
            )
        except Unavailable as exc:
            log.warning("session.refresh_unanswered", session=str(session_id), detail=str(exc))
            return
        except Forbidden as exc:
            if (await _read(setup, session_id)).credential != stored.credential:
                return
            log.info("session.credential_refused", session=str(session_id), reason=exc.detail)
            await _end(setup, session_id)
            raise SessionExpired("Your session has ended. Sign in again to keep working.") from exc
        await _store(setup, session_id, was=stored.credential, issued=issued)


@action
async def revoke(ctx: Context, session_id: uuid.UUID, *, owner: int | None = None) -> None:
    """Given an `owner`, the session must be theirs."""
    statement = _revocation(ctx.now).where(SessionRow.id == session_id)
    if owner is not None:
        statement = statement.where(SessionRow.user_id == owner)
    revoked = await ctx.db.execute(statement)
    if owner is not None and _rows_touched(revoked) == 0:
        raise NotFound("There is no such session.")


@action
async def revoke_all(ctx: Context, user_id: int) -> None:
    await ctx.db.execute(_revocation(ctx.now).where(SessionRow.user_id == user_id))


@action
async def list_for(ctx: Context, session: Session) -> list[SessionInfo]:
    now = ctx.now
    rows = await ctx.db.execute(
        _columns()
        .where(SessionRow.user_id == session.user_id, SessionRow.revoked_at.is_(None))
        .order_by(SessionRow.created_at.desc())
    )
    return [
        SessionInfo(
            id=row.id,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            ip=row.ip,
            user_agent=row.user_agent,
            current=row.id == session.id,
        )
        for row in rows
        if not is_expired(_times(row), now, ctx.settings.session_idle_ttl)
    ]


async def sweep(ctx: Context) -> int:
    now, settings = ctx.now, ctx.settings
    cutoff = now - settings.session_hard_ttl
    idle_cutoff = now - settings.session_idle_ttl - settings.session_hard_ttl
    gone = await ctx.db.execute(
        delete(SessionRow).where(
            (SessionRow.revoked_at < cutoff)
            | (SessionRow.expires_at < cutoff)
            | (SessionRow.last_seen_at < idle_cutoff)
        )
    )
    return _rows_touched(gone)


def _columns() -> Any:
    return select(
        SessionRow.id,
        SessionRow.user_id,
        SessionRow.username,
        SessionRow.created_at,
        SessionRow.expires_at,
        SessionRow.last_seen_at,
        SessionRow.revoked_at,
        SessionRow.ip,
        SessionRow.user_agent,
    )


def _session(row: SessionRow | Row[Any]) -> Session:
    return Session(
        id=row.id,
        user_id=row.user_id,
        username=row.username,
        created_at=row.created_at,
        expires_at=row.expires_at,
        last_seen_at=row.last_seen_at,
    )


def _times(row: SessionRow | Row[Any]) -> SessionTimes:
    return SessionTimes(
        expires_at=row.expires_at, last_seen_at=row.last_seen_at, revoked_at=row.revoked_at
    )


def _revocation(now: datetime) -> Update:
    return update(SessionRow).values(
        revoked_at=func.coalesce(SessionRow.revoked_at, now), credential=NO_CREDENTIAL
    )


def _rows_touched(result: Any) -> int:
    cursor: CursorResult[Any] = result
    return cursor.rowcount


async def _stored(ctx: Context, session_id: uuid.UUID) -> _Stored:
    """Each statement sees what was committed before it began, so a refresh
    another request committed a moment ago is what it reads.
    """
    found = (
        await ctx.db.execute(
            select(
                SessionRow.credential, SessionRow.credential_expires_at, SessionRow.revoked_at
            ).where(SessionRow.id == session_id)
        )
    ).one_or_none()
    if found is None or found.revoked_at is not None or not found.credential:
        raise Unauthenticated("You are not signed in. Sign in to continue.")
    return _Stored(credential=found.credential, expires_at=found.credential_expires_at)


@action
async def _read(ctx: Context, session_id: uuid.UUID) -> _Stored:
    return await _stored(ctx, session_id)


def revoke_at_end(ctx: Context, session_id: uuid.UUID) -> None:
    """For a session the host has refused: the caller raises next, and a
    raise rolls the caller's transaction back.
    """

    async def end(after: Context) -> None:
        await after.db.execute(_revocation(after.now).where(SessionRow.id == session_id))

    ctx.after_end(end)


@action
async def _end(ctx: Context, session_id: uuid.UUID) -> None:
    await ctx.db.execute(_revocation(ctx.now).where(SessionRow.id == session_id))


@action
async def _store(ctx: Context, session_id: uuid.UUID, *, was: bytes, issued: Credential) -> bool:
    written = await ctx.db.execute(
        update(SessionRow)
        .where(SessionRow.id == session_id, SessionRow.credential == was)
        .values(
            credential=credentials.encrypt(issued, ctx.settings),
            credential_expires_at=issued.expires_at,
        )
    )
    return _rows_touched(written) == 1


def _decrypt(blob: bytes, settings: Settings) -> Credential:
    try:
        return credentials.decrypt(blob, settings)
    except CannotDecrypt as exc:
        raise SessionExpired("Your session has ended. Sign in again.") from exc

"""The session and sign-in cookies: what goes into them, their names and their
flags. They are signed so a forged id is refused without a database read; the
key never leaves the backend. They are first-party because the frontend and the
API share one origin.

A cookie signed up to `CLOCK_SLACK` in the future still reads: one process may
sign it with a clock a second ahead of the one that reads it.
"""

import time
import uuid
from dataclasses import asdict
from datetime import timedelta
from typing import Any

from fastapi import Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer

from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.setup import settings
from unicon.services.sign_in import SignInAttempt

log = get_logger(__name__)

SESSION_COOKIE = "unicon_session"
SIGN_IN_COOKIE = "unicon_sign_in"
SESSION_SALT = "unicon-session"
SIGN_IN_SALT = "unicon-sign-in"
PATH = "/"
CLOCK_SLACK = timedelta(seconds=2)


def set_session(response: Response, session: Session) -> None:
    value = _serializer(SESSION_SALT).dumps(session.id.hex)
    _set(response, SESSION_COOKIE, value, settings().session_hard_ttl)


def clear_session(response: Response) -> None:
    _clear(response, SESSION_COOKIE)


def read_session_id(request: Request) -> uuid.UUID | None:
    """None when it is empty, forged or older than the session's hard lifetime."""
    value = request.cookies.get(SESSION_COOKIE)
    raw = _read(value, SESSION_SALT, settings().session_hard_ttl, "session")
    try:
        return None if raw is None else uuid.UUID(hex=str(raw))
    except ValueError:
        log.info("cookies.refused", cookie="session", reason="not a session id")
        return None


def set_sign_in(response: Response, attempt: SignInAttempt) -> None:
    value = _serializer(SIGN_IN_SALT).dumps(asdict(attempt))
    _set(response, SIGN_IN_COOKIE, value, settings().sign_in_ttl)


def clear_sign_in(response: Response) -> None:
    _clear(response, SIGN_IN_COOKIE)


def read_sign_in(request: Request) -> SignInAttempt | None:
    """None when it is empty, forged or older than a sign-in may take."""
    value = request.cookies.get(SIGN_IN_COOKIE)
    payload = _read(value, SIGN_IN_SALT, settings().sign_in_ttl, "sign_in")
    try:
        return None if payload is None else SignInAttempt(**payload)
    except TypeError, ValueError:
        log.info("cookies.refused", cookie="sign_in", reason="not a sign-in")
        return None


def _set(response: Response, name: str, value: str, lifetime: timedelta) -> None:
    response.set_cookie(
        name,
        value,
        max_age=int(lifetime.total_seconds()),
        path=PATH,
        httponly=True,
        samesite="lax",
        secure=settings().secure_cookies,
    )


def _clear(response: Response, name: str) -> None:
    response.delete_cookie(
        name, path=PATH, httponly=True, samesite="lax", secure=settings().secure_cookies
    )


def _read(value: str | None, salt: str, lifetime: timedelta, cookie: str) -> Any:
    """Every refusal is logged with its reason and never the cookie."""
    if not value:
        return None
    try:
        payload, signed = _serializer(salt).loads(value, return_timestamp=True)
    except BadSignature:
        log.info("cookies.refused", cookie=cookie, reason="signature")
        return None
    age = time.time() - signed.timestamp()
    if age > lifetime.total_seconds():
        log.info("cookies.refused", cookie=cookie, reason="expired", age=int(age))
        return None
    if age < -CLOCK_SLACK.total_seconds():
        log.warning("cookies.refused", cookie=cookie, reason="signed in the future", age=int(age))
        return None
    return payload


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings().session_signing_key_bytes, salt=salt)

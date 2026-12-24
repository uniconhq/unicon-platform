"""The two cookies: their names, flags and lifetimes; a signed session id that
is refused when altered, signed under another key or too old; and the sign-in
attempt, which round-trips.
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Request, Response
from itsdangerous import URLSafeTimedSerializer

from unicon.domain.sessions import Session
from unicon.http import cookies
from unicon.services.sign_in import SignInAttempt
from unicon.settings import Settings
from unicon.testing import logged, settings_for_tests

OTHER_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAE"
SESSION = "unicon_session"
SIGN_IN = "unicon_sign_in"
ATTEMPT = SignInAttempt(state="s", verifier="v", nonce="n", next="/contests/4")

pytestmark = pytest.mark.usefixtures("held_setup")


@pytest.fixture
def settings(request: pytest.FixtureRequest) -> Settings:
    """The process's settings, with a test's own over them. No test here
    touches a database."""
    return settings_for_tests(**getattr(request, "param", {}))


def _session() -> Session:
    now = datetime.now(UTC)
    return Session(
        id=uuid.uuid7(),
        user_id=7,
        username="ada",
        created_at=now,
        expires_at=now + timedelta(days=30),
        last_seen_at=now,
    )


def _header(write: Callable[[Response], None]) -> str:
    response = Response()
    write(response)
    return response.headers["set-cookie"]


def _session_value(session: Session) -> str:
    header = _header(lambda response: cookies.set_session(response, session))
    return header.split("; ")[0].removeprefix(f"{SESSION}=")


def _sign_in_value(attempt: SignInAttempt) -> str:
    header = _header(lambda response: cookies.set_sign_in(response, attempt))
    return header.split("; ")[0].removeprefix(f"{SIGN_IN}=")


def _sent(name: str, value: str | None) -> Request:
    headers = [] if value is None else [(b"cookie", f"{name}={value}".encode())]
    return Request({"type": "http", "headers": headers})


def _session_id(value: str | None) -> uuid.UUID | None:
    return cookies.read_session_id(_sent(SESSION, value))


def _attempt(value: str | None) -> SignInAttempt | None:
    return cookies.read_sign_in(_sent(SIGN_IN, value))


@pytest.mark.parametrize(
    ("settings", "secure"),
    [
        ({"public_url": "http://localhost:8080"}, set()),
        ({"public_url": "https://unicon.example.test"}, {"Secure"}),
    ],
    indirect=["settings"],
)
def test_each_cookies_name_flags_path_and_lifetime(secure: set[str]) -> None:
    def written(write: Callable[[Response], None]) -> tuple[str, set[str]]:
        value, *rest = _header(write).split("; ")
        return value.split("=")[0], {each for each in rest if not each.startswith("expires=")}

    flags = {"HttpOnly", "SameSite=lax", "Path=/", *secure}
    month, ten_minutes = f"Max-Age={30 * 24 * 3600}", "Max-Age=600"

    assert written(lambda to: cookies.set_session(to, _session())) == (SESSION, flags | {month})
    assert written(lambda to: cookies.set_sign_in(to, ATTEMPT)) == (SIGN_IN, flags | {ten_minutes})
    assert written(cookies.clear_session) == (SESSION, flags | {"Max-Age=0"})
    assert written(cookies.clear_sign_in) == (SIGN_IN, flags | {"Max-Age=0"})


def test_a_signed_session_cookie_authenticates() -> None:
    session = _session()

    assert _session_id(_session_value(session)) == session.id


def test_an_altered_or_empty_session_cookie_is_refused() -> None:
    value = _session_value(_session())
    altered = value[:-3] + ("aaa" if not value.endswith("aaa") else "bbb")

    assert _session_id(altered) is None
    assert _session_id("") is None
    assert _session_id(None) is None


def test_a_cookie_under_another_key_is_refused_and_logged_without_its_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    key = settings_for_tests(session_signing_key=OTHER_KEY).session_signing_key_bytes
    value = URLSafeTimedSerializer(key, salt="unicon-session").dumps(uuid.uuid7().hex)

    assert _session_id(value) is None
    [refusal] = logged(caplog, "cookies.refused")
    assert (refusal["cookie"], refusal["reason"]) == ("session", "signature")
    assert value not in caplog.text


@pytest.mark.parametrize(
    "settings",
    [{"session_hard_ttl": timedelta(hours=1), "session_idle_ttl": timedelta(hours=1)}],
    indirect=True,
)
def test_a_cookie_older_than_its_lifetime_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _session()
    value, attempt = _session_value(session), _sign_in_value(ATTEMPT)
    now = time.time()

    monkeypatch.setattr(time, "time", lambda: now + timedelta(minutes=9).total_seconds())
    assert (_session_id(value), _attempt(attempt)) == (session.id, ATTEMPT)
    monkeypatch.setattr(time, "time", lambda: now + timedelta(minutes=11).total_seconds())
    assert (_session_id(value), _attempt(attempt)) == (session.id, None)
    monkeypatch.setattr(time, "time", lambda: now + timedelta(hours=2).total_seconds())
    assert _session_id(value) is None


def test_a_cookie_signed_a_second_ahead_reads_and_one_further_ahead_does_not(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = _session()
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 1)
    ahead, attempt = _session_value(session), _sign_in_value(ATTEMPT)
    monkeypatch.setattr(time, "time", lambda: now + 5)
    far_ahead = _session_value(session)
    monkeypatch.setattr(time, "time", lambda: now)

    assert _session_id(ahead) == session.id
    assert _attempt(attempt) is not None
    assert _session_id(far_ahead) is None
    [refusal] = logged(caplog, "cookies.refused")
    assert refusal["reason"] == "signed in the future"
    assert far_ahead not in caplog.text


def test_a_cookie_signed_by_an_earlier_release_still_reads() -> None:
    session_id = uuid.uuid7()
    key = settings_for_tests().session_signing_key_bytes
    session = URLSafeTimedSerializer(key, salt="unicon-session").dumps(session_id.hex)
    attempt = URLSafeTimedSerializer(key, salt="unicon-sign-in").dumps(asdict(ATTEMPT))

    assert (_session_id(session), _attempt(attempt)) == (session_id, ATTEMPT)


def test_the_sign_in_cookie_round_trips_the_attempt() -> None:
    assert _attempt(_sign_in_value(ATTEMPT)) == ATTEMPT
    assert _attempt("garbage") is None
    assert _attempt(None) is None


def test_a_session_cookie_is_not_a_sign_in_cookie() -> None:
    assert _attempt(_session_value(_session())) is None

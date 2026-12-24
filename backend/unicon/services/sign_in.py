"""Sign-in through the host's OpenID Connect provider: the redirect, and the
code exchange that checks state and nonce and makes the session.
"""

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from hmac import compare_digest

from unicon.domain.errors import Forbidden, SignInInvalid
from unicon.domain.next_path import safe_next
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import ActionSetup, Context
from unicon.runtime.held import setup_or_held
from unicon.services import sessions

log = get_logger(__name__)

STATE_BYTES = 32
VERIFIER_BYTES = 32
NONCE_BYTES = 16
STATE_PREFIX = 8


@dataclass(frozen=True, slots=True)
class SignInAttempt:
    """Kept in a signed short-lived cookie between the redirect and the answer."""

    state: str
    verifier: str
    nonce: str
    next: str


@dataclass(frozen=True, slots=True)
class SignInStart:
    url: str
    attempt: SignInAttempt


def start(next_candidate: str | None, *, setup: ActionSetup | None = None) -> SignInStart:
    adapters = setup_or_held(setup).adapters
    attempt = SignInAttempt(
        state=secrets.token_urlsafe(STATE_BYTES),
        verifier=_new_verifier(),
        nonce=secrets.token_urlsafe(NONCE_BYTES),
        next=safe_next(next_candidate),
    )
    url = adapters.identity.sign_in_url(
        state=attempt.state, code_challenge=_challenge(attempt.verifier), nonce=attempt.nonce
    )
    return SignInStart(url=url, attempt=attempt)


def sign_up_url(*, setup: ActionSetup | None = None) -> str | None:
    """None while sign-up is closed."""
    return setup_or_held(setup).adapters.identity.sign_up_url()


def forgejo_url(*, setup: ActionSetup | None = None) -> str:
    """The host's sign-in, sign-up and account settings pages, which the
    platform links to and does not serve.
    """
    return setup_or_held(setup).adapters.identity.public_url()


@action
async def complete(
    ctx: Context,
    *,
    code: str,
    state: str,
    attempt: SignInAttempt | None,
    ip: str | None,
    user_agent: str | None,
    previous_session_id: uuid.UUID | None = None,
) -> tuple[Session, str]:
    """The session the browser already had is ended in the same transaction,
    so the new one is never saved while the old one stays working.
    """
    if attempt is None:
        log.info("sign_in.refused", reason="attempt", state=state[:STATE_PREFIX])
        raise SignInInvalid(
            "This sign-in did not start here, or took too long. Start again from the sign-in page."
        )
    if not compare_digest(attempt.state.encode(), state.encode()):
        log.info("sign_in.refused", reason="state", state=state[:STATE_PREFIX])
        raise SignInInvalid("This sign-in did not start here. Start again from the sign-in page.")
    try:
        signed = await ctx.adapters.identity.complete_sign_in(code=code, verifier=attempt.verifier)
    except Forbidden as exc:
        log.info("sign_in.refused", reason="code", state=state[:STATE_PREFIX])
        raise SignInInvalid(
            "This sign-in could not be finished. Start again from the sign-in page."
        ) from exc
    if signed.nonce is None or not compare_digest(signed.nonce, attempt.nonce):
        log.info("sign_in.refused", reason="nonce", state=state[:STATE_PREFIX])
        raise SignInInvalid("This sign-in did not start here. Start again from the sign-in page.")
    session = await sessions.create(
        ctx, user=signed.user, credential=signed.credential, ip=ip, user_agent=user_agent
    )
    if previous_session_id is not None:
        await sessions.revoke(ctx, previous_session_id)
    log.info("sign_in.completed", user_id=signed.user.id, session=str(session.id))
    return session, attempt.next


def _new_verifier() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(VERIFIER_BYTES)).decode().rstrip("=")


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")

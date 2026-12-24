"""An invite: an organiser asking one person, by their username or by an
email address, into a contest or an organiser's role, or a member of a
contestant asking someone into it. An address matches only the addresses the git
host has confirmed for an account, so an address nobody confirmed never matches.
"""

import hashlib
import re
import secrets
from datetime import datetime, timedelta
from enum import StrEnum

from unicon.domain.errors import InvalidInvite, InviteExpired, WrongStatus
from unicon.domain.registration import EMAIL_MAX
from unicon.domain.roles import Role

TOKEN_BYTES = 32
LIFETIME = timedelta(days=14)
LONGEST_LIFETIME = timedelta(days=90)
SHORTEST_LIFETIME = timedelta(hours=1)
ADDRESS = re.compile(
    r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+"
)
"""The dot-atom form of RFC 5322, lowered."""


class Grant(StrEnum):
    """What an invite gives once accepted. A contestant place registers the
    person or puts them in the contestant it names, and lets them in by the
    contest's invite way."""

    CONTESTANT = "contestant"
    MEMBER = "member"
    ADMIN = "admin"
    MANAGER = "manager"
    OBSERVER = "observer"

    @property
    def role(self) -> Role | None:
        return None if self in (Grant.CONTESTANT, Grant.MEMBER) else Role(self.value)


class InviteStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"


class MailStatus(StrEnum):
    """What became of an invite's mail. One a restart cut short is `failed`."""

    WAITING = "waiting"
    SENT = "sent"
    FAILED = "failed"
    OFF = "off"


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_hash(token: str) -> bytes:
    """Only the hash is stored, so a copy of the database hands out no
    invites."""
    return hashlib.sha256(token.encode()).digest()


def checked_email(value: str) -> str:
    """An address as an invite keeps it: trimmed and lowered. A list of
    addresses, a display name or anything in brackets is refused, since the
    mail goes to exactly the address kept.
    """
    address = value.strip().lower()
    if len(address) > EMAIL_MAX or not ADDRESS.fullmatch(address):
        raise InvalidInvite("That is not an email address. Check it and try again.")
    return address


def checked_target(username: str | None, email: str | None) -> tuple[str | None, str | None]:
    named = username.strip() if username is not None else None
    if (named is None) == (email is None) or named == "":
        raise InvalidInvite("Give either a username or an email address, not both.")
    return named, checked_email(email) if email is not None else None


def checked_lifetime(lifetime: timedelta | None) -> timedelta:
    if lifetime is None:
        return LIFETIME
    if lifetime < SHORTEST_LIFETIME or lifetime > LONGEST_LIFETIME:
        raise InvalidInvite(
            f"An invite can last from an hour to {LONGEST_LIFETIME.days} days. Choose a time "
            "in between."
        )
    return lifetime


def refuse_closed(status: InviteStatus, expires_at: datetime, now: datetime, doing: str) -> None:
    """Expiry is never stored as a status: a pending invite past its expiry
    is read as expired."""
    if status is not InviteStatus.PENDING:
        raise WrongStatus(f"This invite is {status}, so it cannot be {doing}.", current=status)
    if now >= expires_at:
        raise InviteExpired("This invite has expired. Ask whoever sent it for a new one.")

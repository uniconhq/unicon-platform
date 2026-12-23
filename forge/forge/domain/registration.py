"""Registration: an entrant asking to take part in a contest, from the request
to the decision on it, and the ways in `contest.yaml` a person qualifies by.

Every way that admits the person is found and the most lenient wins: one
approved straight away before one an organiser approves, and among equals
the first listed.

An address counts only once the git host has confirmed it is the person's, or
anyone could claim a university's. Forgejo marks every address verified where
`REGISTER_EMAIL_CONFIRM` is off, so a deployment that signs people up itself
turns it on. A pattern is an organiser's, so it is matched under a time
limit, and one that runs past it lets nobody through rather than holding up
everyone else.
"""

import hmac
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

import regex

from forge.domain.definitions import UNDER, Approval, Registration, SignupWay
from forge.domain.errors import (
    DomainNotAllowed,
    InvalidExtension,
    InvalidReason,
    InviteRequired,
    RegistrationClosed,
    WrongInviteCode,
    WrongStatus,
)
from forge.domain.release import in_words

REASON_MAX = 1000
LONGEST_EXTENSION = timedelta(days=365)
EMAIL_MAX = 254
PATTERN_SECONDS = 0.05
"""How long one address may take to match, far more than any sensible
pattern needs."""


class Status(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    REMOVED = "removed"


REGISTERED = (Status.PENDING, Status.APPROVED)
"""The statuses that hold a place and let an entrant's members take part."""


class WayKind(StrEnum):
    INVITE = "invite"
    SIGNUP = "signup"
    ORGANISER = "organiser"


@dataclass(frozen=True, slots=True)
class Qualified:
    way: int | None
    kind: WayKind
    name: str | None
    approval: Approval
    eligibility: dict[str, Any]


ORGANISER = Qualified(None, WayKind.ORGANISER, None, Approval.AUTO, {})
"""How someone an organiser put in an entrant came in: an organiser chose
them, so nothing about them waits for an approval."""


def refuse_closed(rules: Registration, now: datetime) -> None:
    if rules.opens is not None and now < rules.opens:
        raise RegistrationClosed(
            f"Registration opens on {in_words(rules.opens)}. Come back then to register."
        )
    if rules.closes is not None and now >= rules.closes:
        raise RegistrationClosed(f"Registration closed on {in_words(rules.closes)}.")


def asks_address(rules: Registration) -> bool:
    return any(way.signup is not None and way.signup.asks_address for way in rules.ways)


def qualify(
    rules: Registration, *, emails: Sequence[str], code: str | None, invited: bool
) -> Qualified:
    """The way the person qualifies by, the most lenient of every one that
    admits them. When none admits them, the refusal that helps them most.
    """
    if not rules.ways:
        raise RegistrationClosed("This contest does not take registrations.")
    admitted = [found for found in _admitting(rules, emails, code, invited) if found is not None]
    if admitted:
        auto = [found for found in admitted if found.approval is Approval.AUTO]
        return (auto or admitted)[0]
    signups = [way.signup for way in rules.ways if way.signup is not None]
    if any(signup.code is not None and _takes_address(signup, emails) for signup in signups):
        if code is None or not code.strip():
            raise WrongInviteCode(
                "This contest asks for a code. Enter the code the organisers gave you."
            )
        raise WrongInviteCode("That code is not right. Check it with the organisers.")
    if signups:
        raise DomainNotAllowed(
            "This contest takes only some email addresses, and none of yours is one of them. "
            "Ask the organisers which addresses it takes."
        )
    raise InviteRequired(
        "This contest takes only the people its organisers invite. Ask them for an invite."
    )


def asks_code(rules: Registration, *, emails: Sequence[str], invited: bool) -> bool:
    """Whether the person should be asked for a code: a sign-up with a code
    would let them in with it, and no way lets them in without one.
    """
    if any(found is not None for found in _admitting(rules, emails, None, invited)):
        return False
    return any(
        way.signup is not None
        and way.signup.code is not None
        and _takes_address(way.signup, emails)
        for way in rules.ways
    )


def _admitting(
    rules: Registration, emails: Sequence[str], code: str | None, invited: bool
) -> list[Qualified | None]:
    found: list[Qualified | None] = []
    for index, way in enumerate(rules.ways):
        if way.invite is not None:
            found.append(
                Qualified(index, WayKind.INVITE, None, way.approval, {"invited": True})
                if invited
                else None
            )
            continue
        assert way.signup is not None
        found.append(_signed_up(index, way.signup, emails, code))
    return found


def _signed_up(
    index: int, signup: SignupWay, emails: Sequence[str], code: str | None
) -> Qualified | None:
    eligibility: dict[str, Any] = {}
    if signup.code is not None:
        if code is None or not hmac.compare_digest(code.encode(), signup.code.encode()):
            return None
        eligibility["code"] = True
    if signup.asks_address:
        address = _address(signup, emails)
        if address is None:
            return None
        eligibility["email"] = address
    return Qualified(index, WayKind.SIGNUP, signup.name, signup.approval, eligibility)


def _takes_address(signup: SignupWay, emails: Sequence[str]) -> bool:
    return not signup.asks_address or _address(signup, emails) is not None


def _address(signup: SignupWay, emails: Sequence[str]) -> str | None:
    for email in emails:
        if signup.domains is not None and not any(
            domain_matches(domain, email) for domain in signup.domains
        ):
            continue
        if signup.email_pattern is not None and not matches(signup.email_pattern, email):
            continue
        return email
    return None


def domain_matches(domain: str, email: str) -> bool:
    """Whether the address is at the domain, ignoring case. Only a domain
    written `*.<domain>` matches domains under it, a whole label at a time:
    `*.nus.edu.sg` matches `comp.nus.edu.sg`, not `xnus.edu.sg`.
    """
    if len(email) > EMAIL_MAX or "@" not in email:
        return False
    host = email.rpartition("@")[2].lower()
    named = domain.lower()
    if named.startswith(UNDER):
        base = named.removeprefix(UNDER)
        return host == base or host.endswith("." + base)
    return host == named


def matches(pattern: str, email: str) -> bool:
    """Whether the whole address matches, ignoring case, within the time
    limit; a match that runs out of time does not.
    """
    if len(email) > EMAIL_MAX:
        return False
    try:
        return (
            regex.fullmatch(pattern, email, regex.IGNORECASE, timeout=PATTERN_SECONDS) is not None
        )
    except TimeoutError:
        return False


def refuse_undecidable(status: Status, allowed: tuple[Status, ...], doing: str) -> None:
    refused = undecidable_refusal(status, allowed, doing)
    if refused is not None:
        raise refused


def undecidable_refusal(
    status: Status, allowed: tuple[Status, ...], doing: str
) -> WrongStatus | None:
    if status in allowed:
        return None
    return WrongStatus(f"This entrant is {status}, so it cannot be {doing}.", current=status)


def checked_reason(reason: str) -> str:
    trimmed = reason.strip()
    if not trimmed:
        raise InvalidReason("Give a reason, so the entrant knows why.")
    if len(trimmed) > REASON_MAX:
        raise InvalidReason(f"A reason can be at most {REASON_MAX} characters. Shorten it.")
    return trimmed


def checked_tasks(tasks: Sequence[str] | None, known: Sequence[str]) -> tuple[str, ...] | None:
    """The tasks an extension is for, each named once, or none for every
    task.
    """
    if tasks is None:
        return None
    if not tasks:
        raise InvalidExtension("Choose the tasks the extra time is for, or none for every task.")
    for task in tasks:
        if task not in known:
            raise InvalidExtension(f"{task} is not one of the contest's tasks.")
    return tuple(dict.fromkeys(tasks))


def checked_extension(extension: timedelta) -> timedelta:
    """A time extension, whole seconds."""
    if extension < timedelta(0):
        raise InvalidExtension("Extra time cannot be negative.")
    if extension > LONGEST_EXTENSION:
        raise InvalidExtension("Extra time can be at most a year.")
    return timedelta(seconds=int(extension.total_seconds()))

"""An entrant: the one kind of entry a contest has, one or more people who
enter it together. A member's rows of the entrants they left are kept; a
person is a member of at most one entrant in a contest.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from forge.domain.definitions import Approval, ContestDefinition, Locks, State
from forge.domain.errors import EntrantFull, EntrantIncomplete, InvalidEntrantName, RosterLocked

NAME_MAX = 60
DELETED_USER = "Deleted user"
"""What a member whose account is gone is shown as, in place of a username."""


class MemberStatus(StrEnum):
    MEMBER = "member"
    LEFT = "left"


@dataclass(frozen=True, slots=True)
class EntrantRef:
    """The name it is shown under: its own, or its member's username when it
    has none.
    """

    id: uuid.UUID
    name: str


def checked_name(name: str) -> str:
    trimmed = name.strip()
    if not trimmed:
        raise InvalidEntrantName("Give the team a name.")
    if len(trimmed) > NAME_MAX:
        raise InvalidEntrantName(
            f"A team's name can be at most {NAME_MAX} characters. Choose a shorter one."
        )
    if not trimmed.isprintable():
        raise InvalidEntrantName(
            "A team's name can hold only characters that can be printed. Remove the others."
        )
    return trimmed


def refuse_full(taken: int, most: int) -> None:
    """`taken` counts members and pending invites."""
    refused = full_refusal(taken, most)
    if refused is not None:
        raise refused


def full_refusal(taken: int, most: int) -> EntrantFull | None:
    if taken < most:
        return None
    return EntrantFull(
        f"A team in this contest can have at most {most} people, counting the invites "
        "still waiting, and this one is full.",
        limit=most,
    )


def locked(settings: ContestDefinition, now: datetime, *, submitted: bool) -> bool:
    if settings.state is State.ARCHIVED or now >= settings.end:
        return True
    if settings.entrants.locks is Locks.START:
        return now >= settings.start
    return submitted


def refuse_locked(settings: ContestDefinition, now: datetime, *, submitted: bool) -> None:
    refused = locked_refusal(settings, now, submitted=submitted)
    if refused is not None:
        raise refused


def locked_refusal(
    settings: ContestDefinition, now: datetime, *, submitted: bool
) -> RosterLocked | None:
    if not locked(settings, now, submitted=submitted):
        return None
    return RosterLocked(
        "Who is in this team is fixed now. Only the contest's organisers can change it."
    )


def emptied(members: int, *, submitted: bool) -> bool:
    """Whether an entrant left with `members` people goes."""
    return members == 0 and not submitted


def complete(settings: ContestDefinition, members: int) -> bool:
    return members >= settings.entrants.fewest


def refuse_incomplete(settings: ContestDefinition, members: int) -> None:
    fewest = settings.entrants.fewest
    if members < fewest:
        raise EntrantIncomplete(
            f"A team in this contest needs at least {fewest} "
            f"{'member' if fewest == 1 else 'members'}, and this one has {members}. Invite "
            "more people before it can take part.",
            fewest=fewest,
            members=members,
        )


def approved_on_its_own(settings: ContestDefinition, approvals: Iterable[Approval]) -> bool:
    """Whether an entrant whose members came in by ways of `approvals` is
    approved straight away.
    """
    found = list(approvals)
    return complete(settings, len(found)) and all(approval is Approval.AUTO for approval in found)

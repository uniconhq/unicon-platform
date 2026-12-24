"""What a member's own changes to their contestant refuse with before they look
at what they are given. The registration panel says the same refusals as its
flags, so a button is off for exactly the reason its change would give.
"""

from datetime import datetime, timedelta

from unicon.domain import contestants as rules
from unicon.domain import registration
from unicon.domain.definitions import ContestDefinition
from unicon.domain.errors import ContestantsAlone, InContestant, InviteLimit, NotFound, UniconError
from unicon.domain.registration import Status
from unicon.services.contestants.records import (
    MEMBER_DAILY_MAX,
    NO_TEAM_NAME,
    NO_TEAM_TO_INVITE,
    NOT_IN_ONE,
)


def alone_refusal(settings: ContestDefinition, sentence: str) -> ContestantsAlone | None:
    """While everyone enters the contest alone, who have no team to change."""
    return ContestantsAlone(sentence) if settings.contestants.most == 1 else None


def rename_refusal(
    settings: ContestDefinition, now: datetime, status: Status | None, *, submitted: bool
) -> UniconError | None:
    if (alone := alone_refusal(settings, NO_TEAM_NAME)) is not None:
        return alone
    if status is None:
        return NotFound(NOT_IN_ONE)
    return rules.locked_refusal(settings, now, submitted=submitted)


def invite_refusal(
    settings: ContestDefinition, now: datetime, status: Status | None, *, submitted: bool
) -> UniconError | None:
    """Before the person invited is looked at; its room is asked after them
    (`room_refusal`).
    """
    if (alone := alone_refusal(settings, NO_TEAM_TO_INVITE)) is not None:
        return alone
    if status is None:
        return NotFound(NOT_IN_ONE)
    return registration.undecidable_refusal(
        status, registration.REGISTERED, "joined"
    ) or rules.locked_refusal(settings, now, submitted=submitted)


def room_refusal(
    settings: ContestDefinition, now: datetime, *, taken: int, sent: int
) -> UniconError | None:
    """`taken` is its members and the invites waiting; `sent` the invites
    its members sent in the last day.
    """
    return rules.full_refusal(taken, settings.contestants.most) or sent_refusal(sent, now)


def leave_refusal(
    settings: ContestDefinition, now: datetime, status: Status | None, *, submitted: bool
) -> UniconError | None:
    if status is None:
        return NotFound(NOT_IN_ONE)
    return registration.undecidable_refusal(
        status, registration.REGISTERED, "left"
    ) or rules.locked_refusal(settings, now, submitted=submitted)


def move_refusal(
    settings: ContestDefinition, now: datetime, status: Status | None, *, submitted: bool
) -> InContestant | None:
    """Accepting another contestant's invite, for the one the person would
    leave. Someone in none leaves nothing.
    """
    if status is None:
        return None
    if (
        status not in registration.REGISTERED
        or submitted
        or rules.locked(settings, now, submitted=False)
    ):
        return InContestant(
            "You are already in another team in this contest, and can no longer leave it."
        )
    return None


def sent_refusal(sent: int, now: datetime) -> InviteLimit | None:
    """The invites withdrawn since count too."""
    if sent < MEMBER_DAILY_MAX:
        return None
    retry_at = now + timedelta(hours=1)
    return InviteLimit(
        f"Your team has sent {MEMBER_DAILY_MAX} invites in the last day, the most it can. "
        "Send more later.",
        retry_at=retry_at.isoformat(),
    )

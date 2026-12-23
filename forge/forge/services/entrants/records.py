import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from forge.db.tables import Entrant as EntrantRow
from forge.domain.definitions import Locks
from forge.domain.entrants import EntrantRef
from forge.domain.identity import User
from forge.domain.ids import ContestId
from forge.domain.names import EntrantOwner
from forge.domain.registration import Status, WayKind

NO_SUCH_ENTRANT = "There is no such entrant in this contest."
NOT_IN_ONE = "You have not entered this contest."
ENDED = "Entrants cannot change once the contest has ended. Ask the organisers."
ADDRESSES_UNREAD = (
    "Unicon could not check your email addresses just now, so it cannot tell whether you may "
    "register. Try again in a moment."
)
NO_TEAM_NAME = "Everyone enters this contest alone, so there is no team name to give."
NO_TEAM_TO_INVITE = "Everyone enters this contest alone, so there is no team to invite anyone into."
MEMBER_DAILY_MAX = 10
"""A team finds its few people, and no entrant mails strangers through the
platform."""


@dataclass(frozen=True, slots=True)
class Member:
    """`user` is none once their account is gone."""

    user_id: int
    user: User | None
    way_kind: WayKind
    way_name: str | None
    joined_at: datetime


@dataclass(frozen=True, slots=True)
class Invited:
    invite: uuid.UUID
    username: str | None
    email: str | None
    invited_by: int
    by_organiser: bool
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Entrant:
    """`name` is its own name, if it has one; `display_name` the one it is
    shown under. `extension_tasks` none means every task, and its members
    are given only those of them they may see; `complete` whether it has as
    many members as the contest asks.
    """

    id: uuid.UUID
    contest: ContestId
    name: str | None
    display_name: str
    status: Status
    registered_at: datetime
    decided_at: datetime | None
    reason: str | None
    members: tuple[Member, ...]
    invites: tuple[Invited, ...]
    time_extension: timedelta
    extension_tasks: tuple[str, ...] | None
    submitted: bool
    complete: bool
    locked: bool


@dataclass(frozen=True, slots=True)
class Invitation:
    """One of the person's own invites into an entrant of the contest, still
    waiting.
    """

    invite: uuid.UUID
    entrant: EntrantRef
    by_organiser: bool
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Refusal:
    """Why the person cannot register now: the code `register` would refuse with."""

    code: str
    detail: str


@dataclass(frozen=True, slots=True)
class EntryMay:
    """None for each change the person may make, and otherwise the sentence
    the change would refuse with (`refusals`).
    """

    rename: str | None
    invite: str | None
    leave: str | None
    move: str | None


@dataclass(frozen=True, slots=True)
class Mine:
    """What the person's registration panel shows. `asks_code` only when a
    code would let them in; `leaving_deletes` when nobody would be left and
    nothing is submitted.
    """

    entrant: Entrant | None
    invitations: tuple[Invitation, ...]
    registration_open: bool
    can_register: bool
    asks_code: bool
    refused: Refusal | None
    most: int
    fewest: int
    locks: Locks
    may: EntryMay
    leaving_deletes: bool


@dataclass(frozen=True, slots=True)
class Entered:
    """`how` is `made`, `joined` or `already`."""

    entrant: EntrantRef
    status: Status
    how: str


@dataclass(frozen=True, slots=True)
class Standing:
    """`since` is when the person joined, by the package's clock and then
    their member row's id, which is made in order; it tells a first upload
    whether its place was made with them on it.
    """

    entrant: EntrantRow
    owner: EntrantOwner
    members: tuple[int, ...]
    since: tuple[datetime, uuid.UUID]

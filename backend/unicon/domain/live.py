"""What a live update is: a nudge naming one thing that changed by its kind
and id, never what changed, and who may hear it. A page that hears one asks
for the thing through the ordinary routes; the stream is never a second way
to read anything.

A nudge travels through Postgres's `NOTIFY`, whose payloads are limited to
8000 bytes; a nudge is a few hundred at most.
"""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import TypeAdapter, ValidationError

from unicon.domain.ids import ContestId
from unicon.domain.roles import Role, RoleGrant, Scope, holds

CHANNEL = "unicon_live"


class NudgeKind(StrEnum):
    """`results` names a task (released or taken back), `checks` a
    publication. `resync` tells a page that nudges may have been missed, so
    it should refetch what it shows; one naming a `user` tells theirs alone,
    whose audience has just changed.
    """

    GRADING = "grading"
    ANNOUNCEMENT = "announcement"
    QUESTION = "question"
    RESULTS = "results"
    CHECKS = "checks"
    RESYNC = "resync"


@dataclass(frozen=True, slots=True)
class Nudge:
    kind: NudgeKind
    id: str
    user: int | None = None
    scope: Scope | None = None
    contest: ContestId | None = None
    contestant: str | None = None

    def payload(self) -> str:
        written = _NUDGE.dump_json(self, exclude_none=True, exclude={"scope": {"label"}})
        return written.decode()


_NUDGE = TypeAdapter(Nudge)


def read_payload(payload: str) -> Nudge | None:
    """None for a payload that does not read as a nudge, which is passed
    over rather than trusted."""
    try:
        return _NUDGE.validate_json(payload, strict=True)
    except ValidationError:
        return None


@dataclass(frozen=True, slots=True)
class Audience:
    """Who one session's stream speaks to, read when the stream opens and
    again every few minutes while it stays open.
    """

    user_id: int
    grants: tuple[RoleGrant, ...]
    contests: frozenset[ContestId]
    contestants: frozenset[str] = frozenset()


def hears(audience: Audience, nudge: Nudge) -> bool:
    if nudge.kind is NudgeKind.RESYNC and nudge.user is None:
        return True
    if nudge.user is not None and nudge.user == audience.user_id:
        return True
    if nudge.contestant is not None and nudge.contestant in audience.contestants:
        return True
    if nudge.scope is not None and holds(audience.grants, nudge.scope, Role.OBSERVER):
        return True
    return nudge.contest is not None and nudge.contest in audience.contests

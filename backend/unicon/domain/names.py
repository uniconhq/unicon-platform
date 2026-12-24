"""The names people give things, and the rules they follow. A name is a
handle, not a title: it sits in a URL. An org, a contest and a task are
filed under a key (`unicon.domain.keys`), and their name is only a label for
it; the rules also hold for a key, so a test that files a thing under its
name gets a key the git host takes.
"""

import re
import uuid
from dataclasses import dataclass

from unicon.domain.errors import InvalidName

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
CONTEST_OR_TASK_MAX = 24
OTHER_MAX = 40

CONTESTANT_PREFIX = "contestant"


def validate_name(value: str, *, max_length: int = OTHER_MAX) -> str:
    if not NAME.match(value):
        raise InvalidName(
            f"{value!r} cannot be used as a name. Use only lower case letters, digits, hyphens (-) "
            "and underscores (_), starting with a letter or a digit."
        )
    if len(value) > max_length:
        raise InvalidName(
            f"{value!r} is longer than {max_length} characters. Choose a shorter name."
        )
    return value


def validate_contest_or_task_name(value: str) -> str:
    return validate_name(value, max_length=CONTEST_OR_TASK_MAX)


def validate_org_name(value: str) -> str:
    return validate_name(value, max_length=OTHER_MAX)


USERNAME = re.compile(r"[A-Za-z0-9](?:[-._]?[A-Za-z0-9])*", re.ASCII)
USERNAME_MAX = 40


def is_username(value: str) -> bool:
    """Whether `value` can be someone's username at the git host, by Forgejo's
    rule: no two of `-`, `_` and `.` side by side.
    """
    return len(value) <= USERNAME_MAX and USERNAME.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class ContestantOwner:
    """A workspace owned by a contestant, named `contestant` and the id's 32 hex
    digits, with no dot or hyphen between them, so the longest name a
    workspace's repository takes stays within the git host's limit. Never by
    a person's username, which they can change at the git host and someone
    else can then take, nor by a name a contestant can change.
    """

    contestant_id: uuid.UUID

    @property
    def segment(self) -> str:
        return f"{CONTESTANT_PREFIX}{self.contestant_id.hex}"


WorkspaceOwner = ContestantOwner

CONTESTANT_ID = re.compile(r"[0-9a-f]{32}")


def contestant_owner(segment: str) -> ContestantOwner | None:
    digits = segment.removeprefix(CONTESTANT_PREFIX)
    if segment.startswith(CONTESTANT_PREFIX) and CONTESTANT_ID.fullmatch(digits):
        return ContestantOwner(uuid.UUID(hex=digits))
    return None


@dataclass(frozen=True, slots=True)
class OrgProfile:
    """An org's own fields at the git host, which its admin changes."""

    display_name: str | None
    description: str


@dataclass(frozen=True, slots=True)
class Named:
    """An org, a contest or a task by its id."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class ScopeNames:
    """The names of the org, the contest and the task a scope reaches, as far
    down as it does: `acme`, `acme/spring`, `acme/spring/sum`.
    """

    org: str
    contest: str | None = None
    task: str | None = None

    @property
    def path(self) -> str:
        return "/".join(part for part in (self.org, self.contest, self.task) if part)

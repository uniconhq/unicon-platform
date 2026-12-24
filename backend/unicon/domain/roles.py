"""Organiser roles and the scopes they are held at. Roles live at the git host and
are read live; a role at an org or contest covers everything in it.

A scope and an id are both made of keys, never of the names people gave
them, so a role, a row and a repository stay with the thing they were made
for whatever it is called. The functions here are the one place outside the
git host's adapters that knows the id shapes.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from unicon.domain.errors import NotFound
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.names import ScopeNames


class Role(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    OBSERVER = "observer"


RANK = {Role.ADMIN: 3, Role.MANAGER: 2, Role.OBSERVER: 1}


class ScopeKind(StrEnum):
    ORG = "org"
    CONTEST = "contest"
    TASK = "task"


ADDS: dict[ScopeKind, dict[Role, tuple[str, ...]]] = {
    ScopeKind.ORG: {
        Role.OBSERVER: ("See everything here, without changing anything.",),
        Role.MANAGER: (
            "Make contests.",
            "Do everything a contest manager can, in every contest.",
            "Invite people, and give or take the manager and observer roles.",
        ),
        Role.ADMIN: (
            "Change the org's details.",
            "Add and remove the org's grading machines.",
            "Give or take the admin role.",
        ),
    },
    ScopeKind.CONTEST: {
        Role.OBSERVER: ("See everything here, without changing anything.",),
        Role.MANAGER: (
            "Change the schedule, teams, tasks and leaderboards.",
            "Build, publish and rejudge tasks.",
            "Give marks and release results.",
            "Approve and manage contestants.",
            "Post announcements and answer questions.",
            "Freeze and unfreeze the leaderboards.",
            "Invite people, and give or take the manager and observer roles.",
        ),
        Role.ADMIN: (
            "Change the contest's name and description.",
            "Open the contest, put it back to draft, and archive it.",
            "Choose who sees it and how people enter.",
            "Give or take the admin role.",
        ),
    },
    ScopeKind.TASK: {
        Role.OBSERVER: ("See everything here, without changing anything.",),
        Role.MANAGER: (
            "Build, publish and rejudge the task.",
            "Give marks and release results.",
            "Post announcements.",
            "Invite people, and give or take the manager and observer roles.",
        ),
        Role.ADMIN: (
            "Change the task's title and submission limits.",
            "Give or take the admin role.",
        ),
    },
}
"""Words for a person only: the checks themselves are each action's
`require`, so a change to what a role may do changes its line here too."""


@dataclass(frozen=True, slots=True)
class Abilities:
    below: Role | None
    adds: tuple[str, ...]


def abilities() -> dict[ScopeKind, dict[Role, Abilities]]:
    ranked = sorted(Role, key=RANK.__getitem__)
    return {
        kind: {
            role: Abilities(ranked[at - 1] if at > 0 else None, ADDS[kind][role])
            for at, role in enumerate(ranked)
        }
        for kind in ScopeKind
    }


@dataclass(frozen=True, slots=True)
class Scope:
    """`label` is the names it was found by, for messages; it takes no part
    in comparing scopes.
    """

    org: str
    contest: str | None = None
    task: str | None = None
    label: str | None = field(default=None, compare=False)

    @property
    def kind(self) -> ScopeKind:
        if self.task is not None:
            return ScopeKind.TASK
        if self.contest is not None:
            return ScopeKind.CONTEST
        return ScopeKind.ORG

    @property
    def name(self) -> str:
        return self.label or self.path

    @property
    def path(self) -> str:
        return "/".join(part for part in (self.org, self.contest, self.task) if part)

    def lineage(self) -> tuple[Scope, ...]:
        """Broadest first. `a` is in `b.lineage()` exactly when `a.covers(b)`."""
        scopes = [Scope(self.org)]
        if self.contest is not None:
            scopes.append(Scope(self.org, self.contest))
        if self.task is not None:
            scopes.append(self)
        return tuple(scopes)

    def covers(self, other: Scope) -> bool:
        if self.org != other.org:
            return False
        if self.contest is not None and self.contest != other.contest:
            return False
        return self.task is None or self.task == other.task


@dataclass(frozen=True, slots=True)
class RoleGrant:
    scope: Scope
    role: Role


@dataclass(frozen=True, slots=True)
class HeldRole:
    scope: Scope
    role: Role
    names: ScopeNames


def holds(grants: Iterable[RoleGrant], scope: Scope, role: Role) -> bool:
    return any(grant.scope.covers(scope) and RANK[grant.role] >= RANK[role] for grant in grants)


def contest_id_of(scope: Scope) -> ContestId:
    if scope.contest is None:
        raise ValueError(f"{scope.name} is an org, not in a contest")
    return ContestId(f"{scope.org}/{scope.contest}")


def contest_scope(contest: ContestId) -> Scope:
    scope = scope_of_place(contest)
    if scope.kind is not ScopeKind.CONTEST:
        raise NotFound(f"{contest} is not a contest")
    return scope


def contest_id_prefix(org: str) -> str:
    return f"{org}/"


def task_id_of(scope: Scope) -> TaskId:
    if scope.contest is None or scope.task is None:
        raise ValueError(f"{scope.name} is not a task")
    return TaskId(f"{scope.org}/{scope.contest}/{scope.task}")


def task_scope(task: TaskId) -> Scope:
    scope = scope_of_place(task)
    if scope.kind is not ScopeKind.TASK:
        raise NotFound(f"{task} is not a task")
    return scope


def place_of(scope: Scope) -> ContestId | TaskId:
    """An org has no files of its own, and is refused."""
    return task_id_of(scope) if scope.kind is ScopeKind.TASK else contest_id_of(scope)


def scope_of_place(place: str) -> Scope:
    parts = place.split("/")
    if len(parts) not in (2, 3) or not all(parts):
        raise NotFound(f"{place} is neither a contest nor a task")
    return Scope(*parts)


PRIMITIVE_OWNER = "unicon"
"""The one owner primitives have: the platform's own org."""

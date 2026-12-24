"""The one check in front of every route under an org, and the URL of each kind
of scope beside it. An organiser's route asks for a role with `require`,
`listing` or `anywhere`, and a contestant's for the contest or the task to be
one the caller sees. The action a route calls takes what its guard read, so a
request reads it once; the action checks an organiser's role again from it.

For an organiser route a part of the path that is not there is `forbidden`
like a scope the caller may not reach, so the routes tell nobody else what
exists. For a contestant's route both are `not_found` in the same words.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends

from unicon.domain import release as release_domain
from unicon.domain import roles
from unicon.domain.errors import Forbidden
from unicon.domain.roles import Role, Scope, ScopeKind
from unicon.http.deps import CurrentSession
from unicon.services import access, names
from unicon.services import release as release_service
from unicon.services.access import Organiser
from unicon.services.release import SeenContest, SeenTask

PREFIX = {
    ScopeKind.ORG: "/orgs/{org}",
    ScopeKind.CONTEST: "/orgs/{org}/contests/{contest}",
    ScopeKind.TASK: "/orgs/{org}/contests/{contest}/tasks/{task}",
}


async def _contest(org: str, contest: str) -> Scope:
    return await names.scope_at(org, contest)


async def _task(org: str, contest: str, task: str) -> Scope:
    return await names.scope_at(org, contest, task)


ContestAtPath = Annotated[Scope, Depends(_contest)]
TaskAtPath = Annotated[Scope, Depends(_task)]


async def _org_names(org: str) -> tuple[str, ...]:
    return (org,)


async def _contest_names(org: str, contest: str) -> tuple[str, ...]:
    return org, contest


async def _task_names(org: str, contest: str, task: str) -> tuple[str, ...]:
    return org, contest, task


NAMES = {
    ScopeKind.ORG: _org_names,
    ScopeKind.CONTEST: _contest_names,
    ScopeKind.TASK: _task_names,
}


def require(role: Role, at: ScopeKind = ScopeKind.ORG) -> Callable[..., Awaitable[Organiser]]:
    """For a route under the `at` prefix that needs `role` there, counting
    roles held at broader scopes.
    """

    async def guard(
        session: CurrentSession, place: Annotated[tuple[str, ...], Depends(NAMES[at])]
    ) -> Organiser:
        return await access.organiser_at(session, role, *place)

    return guard


def listing(at: ScopeKind = ScopeKind.ORG) -> Callable[..., Awaitable[Organiser | None]]:
    """For a list under the `at` prefix, an org or a contest, that answers
    with the ones the caller holds a role in: None when they hold no role
    there or in it.
    """

    async def guard(
        session: CurrentSession, place: Annotated[tuple[str, ...], Depends(NAMES[at])]
    ) -> Organiser | None:
        return await access.holder_at(session, *place)

    return guard


def anywhere(at: ScopeKind = ScopeKind.ORG) -> Callable[..., Awaitable[Organiser]]:
    """As `listing`, and refused when they hold none."""

    async def guard(
        held: Annotated[Organiser | None, Depends(listing(at))],
        place: Annotated[tuple[str, ...], Depends(NAMES[at])],
    ) -> Organiser:
        if held is None:
            address = "/".join(place)
            raise Forbidden(
                f"This needs a role at {address} or at something in it. Ask an admin of "
                f"{address} if you need one."
            )
        return held

    return guard


def _sees_contest() -> Callable[..., Awaitable[SeenContest]]:
    async def guard(session: CurrentSession, scope: ContestAtPath) -> SeenContest:
        return await release_service.seen(session, roles.contest_id_of(scope))

    return guard


def _sees_task(rule: release_service.Rule) -> Callable[..., Awaitable[SeenTask]]:
    async def guard(session: CurrentSession, scope: TaskAtPath) -> SeenTask:
        return await release_service.seen_task(session, roles.task_id_of(scope), rule)

    return guard


ContestSeen = Annotated[SeenContest, Depends(_sees_contest())]
TaskSeen = Annotated[SeenTask, Depends(_sees_task(release_domain.visible))]
"""A task whose page the caller may read."""
TaskReleased = Annotated[SeenTask, Depends(_sees_task(release_domain.released))]
"""As `TaskSeen`, and once the contest is archived: what the caller made there."""
TaskReached = Annotated[SeenTask, Depends(_sees_task(release_domain.reached))]
"""As `TaskReleased`, and once withdrawn, so a submit is told that it was."""

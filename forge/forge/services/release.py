"""Whether the signed-in person sees a task and may submit to it, worked out on
every read from the settings and the clock. Everything is read as the platform,
since an entrant can read neither, so the contest's own `visibility` is
applied first. Nothing at the git host changes when a task becomes released.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from forge.db.tables import Entrant
from forge.domain import release as rules
from forge.domain.definitions import ContestDefinition
from forge.domain.errors import NotFound, PortError
from forge.domain.ids import ContestId, TaskId
from forge.domain.registration import Status
from forge.domain.release import Closed, Extension
from forge.domain.roles import RoleGrant, contest_id_of, contest_scope, task_scope
from forge.domain.sessions import Session
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import invites, member_lookup, roles
from forge.services.publications import entrant_view, timelines
from forge.services.publications.entrant_view import PublishedTask


@dataclass(frozen=True, slots=True)
class TaskRelease:
    """When it is not open, the first reason why."""

    released: bool
    visible: bool
    open: bool
    closed: Closed | None


@action
async def of_task(ctx: Context, at: SeenTask) -> TaskRelease:
    return of(at.settings, at.published.name, ctx.now, entrant_extension(at.person))


def entrant_extension(person: Reader) -> Extension:
    return timelines.of_entrant(person.entrant)


def of(settings: ContestDefinition, task: str, now: datetime, extension: Extension) -> TaskRelease:
    openness = rules.openness(settings, task, now, extension)
    return TaskRelease(
        released=rules.released(settings, task, now),
        visible=rules.visible(settings, task, now),
        open=openness.open,
        closed=openness.reason,
    )


@dataclass(frozen=True, slots=True)
class Reader:
    """A signed-in person as a contest's reads see them. An accepted invite
    shows them a hidden contest only while they are in no entrant; once they
    are in one, its status decides.
    """

    entrant: Entrant | None
    organises: bool
    invited: bool = False
    grants: tuple[RoleGrant, ...] = ()


async def reader(ctx: Context, session: Session, contest: ContestId) -> Reader:
    """Their roles are read once."""
    entrant = await member_lookup.of_person(ctx, contest, session.user_id)
    invited = entrant is None and await invites.accepted_place(ctx, contest, session.user_id)
    await ctx.let_go()
    grants = await ctx.adapters.orgs.roles_of_user(session.user_id)
    return Reader(
        entrant=entrant,
        organises=roles.reaches(grants, contest_scope(contest)),
        invited=invited,
        grants=grants,
    )


@dataclass(frozen=True, slots=True)
class SeenContest:
    """A contest the signed-in person sees, as the check that they do read
    it, so what follows the check reads none of it again.
    """

    session: Session
    contest: ContestId
    settings: ContestDefinition
    person: Reader


@dataclass(frozen=True, slots=True)
class SeenTask(SeenContest):
    published: PublishedTask

    @property
    def task(self) -> TaskId:
        return self.published.id


@action
async def seen(ctx: Context, session: Session, contest: ContestId) -> SeenContest:
    """`NotFound` unless they see the contest, the same as for one that is
    not there.
    """
    settings = await entrant_view.contest(ctx, contest)
    person = await reader(ctx, session, contest)
    await ctx.let_go()
    if not sees(settings, person):
        raise NotFound(entrant_view.NO_SUCH_CONTEST)
    return SeenContest(session, contest, settings, person)


type Rule = Callable[[ContestDefinition, str, datetime], bool]


@action
async def seen_task(
    ctx: Context, session: Session, task: TaskId, rule: Rule = rules.visible
) -> SeenTask:
    """`NotFound` unless they see the tasks of the contest and the `rule`
    shows this one, the same as for one that is not there. `rules.visible`
    is a task's page, `rules.released` also an archived contest's, and
    `rules.reached` also one withdrawn since.
    """
    contest = contest_id_of(task_scope(task))
    try:
        at = await seen(ctx, session, contest)
    except NotFound as exc:
        raise NotFound(entrant_view.NO_SUCH_TASK) from exc
    published = (
        await entrant_view.task(ctx, task, at.settings)
        if sees_tasks(at.settings, at.person)
        else None
    )
    await ctx.let_go()
    if published is None or not rule(at.settings, published.name, ctx.now):
        raise NotFound(entrant_view.NO_SUCH_TASK)
    return SeenTask(session, contest, at.settings, at.person, published)


async def tasks_shown(ctx: Context, seen: SeenContest) -> list[PublishedTask]:
    """Those of the contest whose page they may read."""
    if not sees_tasks(seen.settings, seen.person):
        return []
    return [
        task
        for task in await entrant_view.tasks(ctx, seen.contest, seen.settings)
        if rules.visible(seen.settings, task.name, ctx.now)
    ]


async def task_shown(ctx: Context, contest: ContestId, task: TaskId) -> bool:
    """Whether whoever sees the contest may read the task's page now, so
    nobody is told of one they cannot see. Forgejo not answering says no.
    """
    try:
        settings = await entrant_view.contest(ctx, contest)
        found = await entrant_view.task(ctx, task, settings)
    except PortError:
        return False
    return found is not None and rules.visible(settings, found.name, ctx.now)


def sees(settings: ContestDefinition, person: Reader) -> bool:
    """Organisers always; anyone else as its visibility says."""
    waiting = person.entrant is not None and person.entrant.status == Status.PENDING
    return rules.contest_visible_to(settings, **_flags(person), waiting=waiting)


def sees_tasks(settings: ContestDefinition, person: Reader) -> bool:
    """As `sees`, but for someone waiting for approval in a hidden contest."""
    return rules.contest_visible_to(settings, **_flags(person))


def sees_leaderboards(settings: ContestDefinition, person: Reader) -> bool:
    """Also anyone at an archived contest with a leaderboard for everyone."""
    return rules.leaderboards_visible_to(settings, **_flags(person))


def _flags(person: Reader) -> dict[str, bool]:
    return {
        "has_session": True,
        "approved": person.entrant is not None and person.entrant.status == Status.APPROVED,
        "invited": person.invited,
        "is_organiser": person.organises,
    }

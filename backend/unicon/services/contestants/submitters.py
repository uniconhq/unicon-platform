"""Who is uploading or submitting to a task, and whether they may now. Every
upload slot and every submit starts here, and `refuse` applies the rules a
submit is checked against before anything is written.

A withdrawn task is no such task to everything but an upload or a submit,
which are told it was withdrawn.
"""

from dataclasses import dataclass, replace
from datetime import datetime

from unicon.db.tables import Contestant as ContestantRow
from unicon.domain import contestants as contestant_rules
from unicon.domain import release as rules
from unicon.domain.definitions import ContestDefinition
from unicon.domain.errors import (
    Archived,
    ContestantChanged,
    NotApproved,
    NotFound,
    PortError,
    TaskClosed,
    TaskWithdrawn,
    Unavailable,
)
from unicon.domain.ids import TaskId, WorkspaceId
from unicon.domain.names import ContestantOwner
from unicon.domain.registration import Status
from unicon.domain.release import Closed, Extension
from unicon.domain.roles import contest_id_of, task_scope
from unicon.domain.sessions import Session
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import member_lookup
from unicon.services.contestants import places, queries
from unicon.services.publications import contestant_view, timelines
from unicon.services.publications.contestant_view import PublishedTask
from unicon.services.release import SeenTask
from unicon.services.turns import Turns

log = get_logger(__name__)

NOT_APPROVED = "Only approved contestants of this contest can submit to its tasks."


@dataclass(frozen=True, slots=True)
class Person:
    """A signed-in person at a released task. `workspace` is none outside an
    approved contestant, so somebody removed no longer reads what they handed
    in. Its parts are made when they are first needed.
    """

    session: Session
    task: TaskId
    settings: ContestDefinition
    published: PublishedTask
    contestant: ContestantRow | None
    workspace: WorkspaceId | None
    members: tuple[int, ...] = ()


async def person(ctx: Context, seen: SeenTask) -> Person:
    contest, session, task = seen.contest, seen.session, seen.task
    standing = await queries.standing(ctx, contest, session.user_id)
    if standing is None:
        return Person(session, task, seen.settings, seen.published, None, None)
    approved = standing.contestant.status == Status.APPROVED
    return Person(
        session,
        task,
        seen.settings,
        seen.published,
        standing.contestant,
        ctx.adapters.workspaces.workspace_of(contest, standing.owner) if approved else None,
        standing.members,
    )


def arrival(ctx: Context, arrived: datetime | None) -> datetime:
    """`arrived` is read by the route before it checked the session, so a
    slow check or a credential's refresh never makes it late. Never later
    than now.
    """
    return ctx.now if arrived is None else min(arrived, ctx.now)


def refuse(person: Person, *, at: datetime) -> tuple[ContestantRow, WorkspaceId]:
    """Each rule's own refusal, stopping at the first, or the approved
    contestant and its workspace.
    """
    openness = rules.openness(person.settings, person.published.name, at, extension(person))
    match openness.reason:
        case Closed.NOT_RELEASED:
            raise NotFound(contestant_view.NO_SUCH_TASK)
        case Closed.WITHDRAWN:
            raise TaskWithdrawn(
                "This task was withdrawn from the contest, so it takes no submissions.",
                reason=Closed.WITHDRAWN.value,
            )
        case Closed.ARCHIVED:
            raise Archived("This contest is archived, so it takes no more submissions.")
        case Closed.CLOSED:
            closed = close(person)
            raise TaskClosed(
                f"This task closed for you on {rules.in_words(closed)}, so it takes no more "
                "submissions from you.",
                reason=Closed.CLOSED.value,
                closed_at=closed.isoformat(),
            )
        case Closed.NOT_APPROVED | None:
            pass
    row = person.contestant
    if row is None or row.status != Status.APPROVED:
        raise NotApproved(NOT_APPROVED)
    contestant_rules.refuse_incomplete(person.settings, len(person.members))
    assert person.workspace is not None
    return row, person.workspace


def close(person: Person) -> datetime:
    entry = person.settings.entry(person.published.name)
    assert entry is not None, "a task the contest does not list is not released"
    return rules.close_of(person.settings, entry, extension(person))


def extension(person: Person) -> Extension:
    if person.contestant is None:
        return Extension()
    return timelines.of_contestant(person.contestant)


async def hold_standing(ctx: Context, person: Person) -> Person:
    """Hold the person's contestant until the unit of work ends, so no change
    of who is in it or of its extension passes this submit. The contestant is
    read again under the hold, so a change that committed after the first
    read is seen.
    """
    if person.contestant is None:
        return person
    row = await queries.hold_for_reading(ctx, person.contestant.id)
    contest = contest_id_of(task_scope(person.task))
    member = await queries.membership(ctx, contest, person.session.user_id)
    if row is None or member is None or member.contestant_id != row.id:
        raise ContestantChanged("Your team changed while you were submitting. Submit again.")
    members = tuple(await member_lookup.member_ids(ctx, row.id))
    return replace(person, contestant=row, members=members)


PLACES_AT_ONCE = 4
_room = Turns(PLACES_AT_ONCE)


async def open_place(ctx: Context, person: Person) -> None:
    """Make the contestant's place to submit the task, and make sure it is
    still approved once it is made.

    The place is made first, holding nothing: making it takes Forgejo
    seconds in a rush, and a row held that long keeps a connection from
    everyone else, so a burst of first uploads once ran the pool dry. A
    removal can land while it is made, so the contestant's row is then held and
    read again, and one removed has the access just given taken away again.

    At most `PLACES_AT_ONCE` are made at a time in a process. Making one is
    about fifteen calls to Forgejo, and a burst of a hundred at once
    otherwise shares its client's few calls between them all, so every
    place finishes together, past the proxy's minute. One still waiting when
    the proxy gives up is made all the same.
    """
    user_id = person.session.user_id
    row = person.contestant
    if row is None or row.status != Status.APPROVED:
        raise NotApproved(NOT_APPROVED)
    try:
        approved = await places.make(
            ctx, row.contest_id, row.id, person.task, _room(), for_user=user_id
        )
    except PortError as exc:
        log.warning(
            "submitters.place_failed",
            task=person.task,
            error=type(exc).__name__,
            detail=exc.detail,
        )
        raise Unavailable("The server did not answer. Try again in a moment.") from None
    if not approved:
        raise NotApproved(NOT_APPROVED)
    log.info("submitters.place_opened", task=person.task, user_id=user_id)


async def place_of(ctx: Context, task: TaskId, user_id: int) -> WorkspaceId:
    """No call to Forgejo is made. `NotFound` for someone in no contestant."""
    contest = contest_id_of(task_scope(task))
    found = await queries.membership(ctx, contest, user_id)
    if found is None:
        raise NotFound(contestant_view.NO_SUCH_TASK)
    return ctx.adapters.workspaces.workspace_of(contest, ContestantOwner(found.contestant_id))

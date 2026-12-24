"""Making a contest, listing an org's contests and reading one.

A step of `create` that fails fails the request, and the contest the try made
is removed again, best effort, before the person is told.
"""

from dataclasses import dataclass
from datetime import datetime

from unicon.domain.definitions import CONTEST_FILE, State, parse_contest, starter_contest, title_of
from unicon.domain.errors import PortError
from unicon.domain.identity import PLATFORM, Identity
from unicon.domain.ids import ContestId, OrgId
from unicon.domain.names import Named, validate_contest_or_task_name
from unicon.domain.roles import Role, Scope, contest_id_of, contest_scope, holds
from unicon.domain.yaml_models import InvalidDefinition
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import making, may, names
from unicon.services.access import Organiser, require

log = get_logger(__name__)


@action
async def create(
    ctx: Context, organiser: Organiser, org: OrgId, name: str, *, title: str | None = None
) -> Named:
    """Needs the manager role at the org, which also shows the org is there.
    `Conflict` when the name is taken.
    """
    require(organiser, Scope(org), Role.MANAGER)
    validate_contest_or_task_name(name)
    contest = await names.reserve_contest(ctx, org, name)
    scope = contest_scope(contest)
    starter = {CONTEST_FILE: starter_contest(title_of(title, name), ctx.now)}
    made = making.undo_on_rollback(ctx, "contests", contest=contest)
    try:
        await making.place(
            made,
            "contest",
            contest,
            ctx.adapters.content.create_contest(org, str(scope.contest), starter),
            lambda: ctx.adapters.content.delete_place(contest),
        )
        await ctx.adapters.content.secure(contest)
    except PortError as exc:
        raise making.failure(exc, "contests.step_failed", contest=contest) from None
    log.info("contests.created", contest=contest, user_id=organiser.user.id)
    return Named(contest, name)


@dataclass(frozen=True, slots=True)
class Listed:
    """State, start and end are none when `contest.yaml` does not read.
    `may` is told here since it holds even while the file does not read.
    """

    id: str
    name: str
    state: State | None
    start: datetime | None
    end: datetime | None
    may: may.PlaceMay


@action
async def list_contests(ctx: Context, organiser: Organiser, org: OrgId) -> tuple[Listed, ...]:
    """A contest the organiser does not observe has its settings read as
    the platform, for its state and dates alone. The connection is let go of
    before the contests' settings are read, one read of the git host each.
    """
    observer = holds(organiser.grants, Scope(org), Role.OBSERVER)
    listed = (
        await ctx.adapters.content.list_contests(organiser.identity, org)
        if observer
        else sorted(
            {
                contest_id_of(grant.scope)
                for grant in organiser.grants
                if grant.scope.org == org and grant.scope.contest is not None
            }
        )
    )
    found = await names.named(ctx, listed)
    await ctx.let_go()
    return tuple(
        [
            await _listed(
                ctx,
                organiser.identity if observer else PLATFORM,
                each,
                may.at_place(organiser.grants, contest_scope(ContestId(each.id))),
            )
            for each in found
        ]
    )


@action
async def read(ctx: Context, organiser: Organiser, contest: ContestId) -> Listed:
    """Needs the observer role at the contest."""
    require(organiser, contest_scope(contest), Role.OBSERVER)
    found = Named(contest, await names.name_of(ctx, contest))
    await ctx.let_go()
    return await _listed(
        ctx, organiser.identity, found, may.at_place(organiser.grants, contest_scope(contest))
    )


async def _listed(ctx: Context, as_: Identity, contest: Named, allowed: may.PlaceMay) -> Listed:
    try:
        found = await ctx.adapters.content.read_file(as_, ContestId(contest.id), CONTEST_FILE)
        settings = parse_contest(found.content)
    except PortError, InvalidDefinition:
        return Listed(contest.id, contest.name, None, None, None, allowed)
    return Listed(contest.id, contest.name, settings.state, settings.start, settings.end, allowed)

"""How the whole site's machines and gradings are, for its operator."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from unicon.db.tables import Grading
from unicon.domain.errors import PortError
from unicon.domain.grading import WAITING, WALL_CEILING, GradingStatus
from unicon.domain.machines import OUTDATED
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import names


@dataclass(frozen=True, slots=True)
class MachineStatus:
    """`org` is the name of the org it belongs to, none for the platform's
    own. `outdated` is a Standard machine that takes no gradings until it is
    updated."""

    name: str
    org: str | None
    online: bool
    outdated: bool


@dataclass(frozen=True, slots=True)
class SiteStatus:
    """`machines` is none when the CI did not answer. `waiting` counts the
    gradings no machine has begun, and `waiting_since` is when the first of
    them was made. `overdue` counts those running for longer than a pipeline
    may take."""

    machines: list[MachineStatus] | None
    waiting: int
    waiting_since: datetime | None
    overdue: int


@action
async def read(ctx: Context) -> SiteStatus:
    waiting, since = (
        await ctx.db.execute(
            select(func.count(), func.min(Grading.queued_at)).where(Grading.status.in_(WAITING))
        )
    ).one()
    overdue = await ctx.db.scalar(
        select(func.count())
        .select_from(Grading)
        .where(
            Grading.status == GradingStatus.RUNNING,
            Grading.started_at < ctx.now - WALL_CEILING,
        )
    )
    return SiteStatus(await _machines(ctx), waiting, since, overdue or 0)


async def _machines(ctx: Context) -> list[MachineStatus] | None:
    orgs = await names.org_ids(ctx)
    called = await names.names_of(ctx, orgs)
    try:
        return [
            MachineStatus(
                each.name,
                called[org] if org is not None else None,
                each.online,
                OUTDATED in each.labels,
            )
            for org in (None, *orgs)
            for each in await ctx.adapters.machines.of(org)
        ]
    except PortError:
        return None

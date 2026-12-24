"""The contest's freeze, where it stands, and a manager ending it early."""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import select

from unicon.db.tables import FreezeEnd
from unicon.domain.definitions import Freeze
from unicon.domain.errors import ConfirmationRequired, NotFound
from unicon.domain.ids import ContestId
from unicon.domain.leaderboards import frozen_since
from unicon.domain.release import in_words
from unicon.domain.roles import Role, contest_scope
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import contestants, locks
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view

log = get_logger(__name__)

NO_FREEZE: Final = "The contest has no freeze to end."


@dataclass(frozen=True, slots=True)
class FreezeState:
    """`until` and `from_` are none with no freeze; `ended_*` are set when a manager
    ended it early, `ended_by_name` none when the git host does not say."""

    from_: datetime | None
    until: datetime | str | None
    active: bool
    ended_by: int | None = None
    ended_by_name: str | None = None
    ended_at: datetime | None = None


async def _freeze_end(ctx: Context, contest: ContestId, freeze: Freeze | None) -> FreezeEnd | None:
    if freeze is None:
        return None
    return await ctx.db.scalar(
        select(FreezeEnd).where(
            FreezeEnd.contest_id == contest, FreezeEnd.freeze_from == freeze.from_
        )
    )


async def freeze_ended(ctx: Context, contest: ContestId, freeze: Freeze | None) -> bool:
    return await _freeze_end(ctx, contest, freeze) is not None


@action
async def freeze_state(ctx: Context, organiser: Organiser, contest: ContestId) -> FreezeState:
    """For an observer of the contest."""
    require(organiser, contest_scope(contest), Role.OBSERVER)
    settings = await contestant_view.contest(ctx, contest)
    freeze = settings.freeze
    if freeze is None:
        return FreezeState(None, None, active=False)
    row = await _freeze_end(ctx, contest, freeze)
    active = frozen_since(freeze, ctx.now, row is not None) is not None
    if row is None:
        return FreezeState(freeze.from_, freeze.until, active)
    name = await contestants.username_of(ctx, row.ended_by) or None
    return FreezeState(freeze.from_, freeze.until, active, row.ended_by, name, row.ended_at)


@action
async def end_freeze(
    ctx: Context, organiser: Organiser, contest: ContestId, *, confirmed: bool = False
) -> bool:
    """End the contest's freeze early, for a manager of the contest. Without
    `confirmed`, `ConfirmationRequired` says what becomes visible. A freeze
    already ended or not started stays as it is. Whether a row was added.
    """
    require(organiser, contest_scope(contest), Role.MANAGER)
    # A save of the settings in flight cannot move the freeze's `from` under it.
    await locks.hold_rules(ctx, contest)
    settings = await contestant_view.contest(ctx, contest)
    freeze = settings.freeze
    if freeze is None:
        raise NotFound(NO_FREEZE)
    if await freeze_ended(ctx, contest, freeze):
        return False
    if frozen_since(freeze, ctx.now, ended=False) is None:
        # Not started yet, or past its `until`: nothing to end.
        return False
    if not confirmed:
        raise ConfirmationRequired(_end_words(freeze), action="end_freeze")
    ctx.db.add(
        FreezeEnd(
            contest_id=contest,
            freeze_from=freeze.from_,
            ended_by=organiser.user.id,
            ended_at=ctx.now,
        )
    )
    await ctx.db.flush()
    log.info("freeze.ended", contest=contest, by=organiser.user.id)
    return True


def _end_words(freeze: Freeze) -> str:
    return (
        "Every leaderboard will show every viewer each row as it stands, with the submissions "
        f"made since {in_words(freeze.from_)} and the marks on other rows. This freeze cannot "
        "be put back, but another, starting at another time, can be set."
    )

"""A manager ending a contest's freeze early, asked first, and a freeze that has
not started or has already ended."""

import pytest
from sqlalchemy import func, select

from tests.services.conftest import SPRING, Acme, organiser, write_contest
from tests.services.test_leaderboards import (
    CONTEST,
    FREEZE_FROM,
    FROZEN,
    OPEN,
    _contestant,
    _frozen_contest,
    _standings,
    at,
)
from tests.services.test_publication_checks import BEFORE_CLOSE, ISLANDS, _checked
from unicon.db.tables import FreezeEnd
from unicon.domain.errors import ConfirmationRequired, Forbidden, NotFound
from unicon.domain.roles import Role
from unicon.runtime.setup import Setup
from unicon.services.results import freeze
from unicon.testing import FakeClock


async def test_the_freeze_ends_at_its_until_and_ending_it_then_adds_nothing(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    until = FROZEN.replace("until: organisers", "until: 2026-09-26T14:55:00Z")
    await _frozen_contest(setup, acme, clock, until)
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)

    frozen = await _standings(setup, None)
    clock.set(at(14, 56))
    ended = await _standings(setup, None)

    assert [row.frozen for row in frozen.rows] == [1, 1]
    assert ended.frozen_from is None
    assert [row.frozen for row in ended.rows] == [0, 0]
    assert [row.cells[2].number for row in ended.rows] == [1, 2]
    assert await freeze.end_freeze(setup, manager, SPRING) is False
    state = await freeze.freeze_state(setup, manager, SPRING)
    assert (state.active, state.ended_by) == (False, None)


async def _freeze_ends(setup: Setup) -> int:
    async with setup.unit_of_work() as ctx:
        return await ctx.db.scalar(select(func.count()).select_from(FreezeEnd)) or 0


async def test_a_manager_of_the_contest_ends_the_freeze_early_asked_first_and_once(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    await _frozen_contest(setup, acme, clock, FROZEN)
    for user, scope, role in ((11, ISLANDS, Role.MANAGER), (12, CONTEST, Role.OBSERVER)):
        acme.fake.add_user(user, f"organiser{user}")
        await acme.fake.orgs.grant_role(user, scope, role)
        refused = await organiser(setup, acme.fake, user, scope, role)
        with pytest.raises(Forbidden):
            await freeze.end_freeze(setup, refused, SPRING, confirmed=True)
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)

    with pytest.raises(ConfirmationRequired) as asked:
        await freeze.end_freeze(setup, manager, SPRING)
    assert asked.value.extra == {"action": "end_freeze"}
    assert [row.frozen for row in (await _standings(setup, None)).rows] == [1, 1]

    assert await freeze.end_freeze(setup, manager, SPRING, confirmed=True) is True
    ended = await _standings(setup, None)
    assert ended.frozen_from is None
    assert [row.frozen for row in ended.rows] == [0, 0]
    state = await freeze.freeze_state(setup, manager, SPRING)
    assert (state.from_, state.active, state.ended_by, state.ended_by_name) == (
        FREEZE_FROM,
        False,
        7,
        "ada",
    )
    assert state.ended_at == BEFORE_CLOSE
    # Ending it again answers the first end, which stays.
    assert await freeze.end_freeze(setup, manager, SPRING, confirmed=True) is False
    assert await _freeze_ends(setup) == 1

    # A freeze written again with a later `from` freezes afresh.
    await write_contest(acme.fake, FROZEN.replace("14:00:00Z", "14:40:00Z"))
    again = await _standings(setup, None)
    assert again.frozen_from == at(14, 40)
    assert [row.frozen for row in again.rows] == [0, 1]
    assert (await freeze.freeze_state(setup, manager, SPRING)).active

    await write_contest(acme.fake, OPEN)
    with pytest.raises(NotFound):
        await freeze.end_freeze(setup, manager, SPRING, confirmed=True)


async def test_ending_a_freeze_before_its_from_adds_nothing_and_it_still_starts_then(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(at(13, 0))
    islands = await _checked(setup, acme, contest=FROZEN)
    await _contestant(setup, acme, islands, 20)
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)

    # The freeze has not started, so there is nothing to end: it answers as
    # it stands, asks nothing and adds no row.
    assert await freeze.end_freeze(setup, manager, SPRING) is False
    assert await _freeze_ends(setup) == 0
    clock.set(at(14, 50))
    assert (await _standings(setup, None)).frozen_from == FREEZE_FROM
    assert (await freeze.freeze_state(setup, manager, SPRING)).active

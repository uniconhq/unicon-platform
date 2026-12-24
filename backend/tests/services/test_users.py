"""An account looked up at Forgejo is kept for a minute, and forgotten as it is
deactivated or deleted.
"""

from collections.abc import Awaitable, Callable

import pytest

from tests.services.conftest import signed_in
from unicon.domain.sessions import Session
from unicon.runtime.setup import Setup
from unicon.services import account, users
from unicon.testing import FakeAdapters, FakeClock


async def test_an_account_is_asked_for_once_a_minute(
    setup: Setup, fake: FakeAdapters, clock: FakeClock
) -> None:
    async def asked() -> int:
        async with setup.unit_of_work() as ctx:
            assert (await users.find(ctx, 8)).username == "bob"
        return len(fake.calls_to("find_user"))

    assert [await asked(), await asked()] == [1, 1]
    clock.advance(users.KEPT)
    assert await asked() == 2


@pytest.mark.parametrize("removed", [account.deactivate, account.delete])
async def test_a_removed_account_is_forgotten_at_once(
    setup: Setup, fake: FakeAdapters, removed: Callable[[Setup, Session], Awaitable[None]]
) -> None:
    session = await signed_in(setup, fake, 8)
    async with setup.unit_of_work() as ctx:
        assert (await users.find(ctx, 8)).active

    await removed(setup, session)

    async with setup.unit_of_work() as ctx:
        found = await users.find_or_none(ctx, 8)
        assert found is None or not found.active

"""What the plugin gives a dependant beyond its fixtures: a contestant and its
members written in one call, and the settings type for an override.
"""

from datetime import timedelta

from sqlalchemy import select

import unicon.testing
from unicon.db.tables import Contestant, ContestantMember
from unicon.domain.ids import ContestId
from unicon.runtime.setup import Setup
from unicon.settings import Settings
from unicon.testing import register_contestant


def test_the_settings_type_is_the_packages() -> None:
    assert unicon.testing.Settings is Settings


async def test_a_contestant_is_registered_with_a_status_an_extension_and_its_members(
    setup: Setup,
) -> None:
    alone = await register_contestant(setup, ContestId("acme/spring"), 8)
    together = await register_contestant(
        setup,
        ContestId("acme/autumn"),
        8,
        9,
        name="Adders",
        status="pending",
        time_extension=timedelta(minutes=5),
    )

    async with setup.unit_of_work() as ctx:
        rows = await ctx.db.scalars(select(Contestant).order_by(Contestant.contest_id))
        found = [(row.id, row.name, row.status, row.time_extension_seconds) for row in rows]
        members = await ctx.db.scalars(
            select(ContestantMember.user_id).where(ContestantMember.contestant_id == together)
        )
        held = sorted(members)
    assert found == [(together, "Adders", "pending", 300), (alone, None, "approved", 0)]
    assert held == [8, 9]

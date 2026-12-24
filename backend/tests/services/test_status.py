"""What the operator reads of the whole site: each machine and whose it is,
and the gradings that wait or run for too long.
"""

from datetime import timedelta

from tests.services.conftest import ACME, Acme
from tests.services.test_read_artifacts import _grading, _islands
from unicon.domain.grading import WALL_CEILING, GradingStatus
from unicon.domain.machines import OUTDATED, STANDARD
from unicon.runtime.setup import Setup
from unicon.services import machines, status
from unicon.services.grading.rows import find
from unicon.testing import FakeClock


async def test_it_names_every_machine_and_whose_it_is(setup: Setup, acme: Acme) -> None:
    await machines.add_ours(setup, "Lab PC 1")
    old = await machines.add(setup, acme.ada, ACME, "Laptop")
    acme.fake.ci.declare(old.id, [STANDARD, OUTDATED])

    seen = (await status.read(setup)).machines
    assert seen is not None
    assert seen[1:] == [
        status.MachineStatus("Lab PC 1", None, online=False, outdated=False),
        status.MachineStatus("Laptop", "acme", online=True, outdated=True),
    ]


async def test_it_counts_what_waits_since_when_and_what_runs_too_long(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    islands = await _islands(setup, acme)
    before = await status.read(setup)
    clock.advance(timedelta(minutes=1))
    row = await _grading(setup, acme, islands)

    waits = await status.read(setup)
    assert (waits.waiting, waits.waiting_since) == (before.waiting + 1, before.waiting_since)

    async with setup.unit_of_work() as ctx:
        grading = await find(ctx, row)
        assert grading is not None
        grading.status, grading.started_at = GradingStatus.RUNNING, ctx.now
    clock.advance(WALL_CEILING)
    begun = await status.read(setup)
    assert (begun.waiting, begun.overdue) == (before.waiting, 0)
    clock.advance(timedelta(seconds=1))
    assert (await status.read(setup)).overdue == 1


async def test_without_the_ci_it_still_counts_the_gradings(setup: Setup, acme: Acme) -> None:
    acme.fake.unavailable = True

    found = await status.read(setup)

    assert (found.machines, found.waiting) == (None, 0)

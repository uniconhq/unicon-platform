"""An org's Machines section: its admin adds a machine under a name they
give, given the one-line command and, apart, the token the script asks
for; lists the org's machines with what each has; and removes one at once.
A manager may do none of it, and the operator adds the platform's own the
same way.
"""

import pytest

from forge.adapters.ci.fake import FAKE_SPEC
from forge.domain.errors import Conflict, Forbidden, InvalidName, NotFound
from forge.domain.machines import NAME_MAX, Pool, labels_of, org_label
from forge.domain.roles import Role, Scope
from forge.runtime.setup import Setup
from forge.services import machines
from forge.testing import APP_URL, FORGE_URL
from tests.services.conftest import ACME, Acme, organiser

LAB = "Lab PC 3 (RTX 4090)"


async def test_an_admin_adds_a_machine_and_sees_it_once_it_starts(setup: Setup, acme: Acme) -> None:
    added = await machines.add(setup, acme.ada, ACME, f"  {LAB} ")

    assert added.command.startswith(
        f"curl -fsSLo setup.py {APP_URL}/machines/setup.py && sudo python3 setup.py setup "
        f"--server {FORGE_URL} --uuid "
    )
    assert added.command.endswith(" --owner org-acme")
    assert added.token and added.token not in added.command
    [before] = await machines.listed(setup, acme.ada, ACME)
    assert (before.id, before.name, before.spec) == (added.id, LAB, None)

    acme.fake.ci.declare(added.id, labels_of(FAKE_SPEC, org_label(ACME)))
    [after] = await machines.listed(setup, acme.ada, ACME)
    assert (after.online, after.spec) == (True, FAKE_SPEC)


@pytest.mark.parametrize(
    ("name", "refused"),
    [
        (" ", "Give the machine a name."),
        ("x" * (NAME_MAX + 1), f"A machine's name can be at most {NAME_MAX} characters."),
        ("Lab\tPC", "A machine's name can hold only characters that can be printed."),
    ],
)
async def test_a_machine_needs_a_short_printable_name(
    setup: Setup, acme: Acme, name: str, refused: str
) -> None:
    with pytest.raises(InvalidName, match=refused):
        await machines.add(setup, acme.ada, ACME, name)

    assert await machines.listed(setup, acme.ada, ACME) == []


async def test_no_two_of_an_owners_machines_share_a_name(setup: Setup, acme: Acme) -> None:
    await machines.add(setup, acme.ada, ACME, LAB)

    with pytest.raises(Conflict, match="There is already a machine called lab pc 3"):
        await machines.add(setup, acme.ada, ACME, LAB.lower())

    assert (await machines.add_ours(setup, LAB)).name == LAB
    assert len(await machines.listed(setup, acme.ada, ACME)) == 1


async def test_an_admin_removes_a_machine_at_once(setup: Setup, acme: Acme) -> None:
    added = await machines.add(setup, acme.ada, ACME, LAB)

    await machines.remove(setup, acme.ada, ACME, added.id)

    assert await machines.listed(setup, acme.ada, ACME) == []
    with pytest.raises(NotFound):
        await machines.remove(setup, acme.ada, ACME, added.id)


async def test_the_operator_adds_the_platforms_own_machine(setup: Setup, acme: Acme) -> None:
    added = await machines.add_ours(setup, LAB)

    assert added.command.endswith("--owner ours")
    assert await machines.listed(setup, acme.ada, ACME) == []


async def test_a_manager_may_not_touch_the_orgs_machines(setup: Setup, acme: Acme) -> None:
    await acme.fake.orgs.grant_role(8, Scope("acme"), Role.MANAGER)
    manager = await organiser(setup, acme.fake, 8, Scope("acme"), Role.MANAGER)

    for call in (
        machines.listed(setup, manager, ACME),
        machines.add(setup, manager, ACME, LAB),
        machines.remove(setup, manager, ACME, 1),
    ):
        with pytest.raises(Forbidden):
            await call


async def test_a_ci_that_does_not_answer_only_drops_the_notes_and_choices(
    setup: Setup, acme: Acme
) -> None:
    acme.fake.unavailable = True
    async with setup.unit_of_work() as ctx:
        notes = await machines.pool_notes(ctx, ACME, Pool.THEIRS)
        offered = await machines.choices(ctx, ACME, Pool.OURS)
    acme.fake.unavailable = False

    assert notes == []
    assert [each.id for each in offered] == ["ours"]

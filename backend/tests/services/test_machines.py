"""An org's Machines section: its admin adds, lists and removes machines. A manager
may do none of it, and the operator adds the platform's own the same way.
"""

import pytest

from tests.services.conftest import ACME, Acme, organiser
from unicon.adapters.ci.fake import FAKE_SPEC
from unicon.domain.errors import Conflict, Forbidden, InvalidName, NotFound
from unicon.domain.machines import (
    NAME_MAX,
    OUTDATED,
    STANDARD,
    UNREADABLE,
    Ask,
    Pool,
    labels_of,
    org_label,
)
from unicon.domain.roles import Role, Scope
from unicon.runtime.setup import Setup
from unicon.services import machines
from unicon.testing import APP_URL, FORGEJO_URL, STANDARD_IMAGE

LAB = "Lab PC 3 (RTX 4090)"


async def test_an_admin_adds_a_machine_and_sees_it_once_it_starts(setup: Setup, acme: Acme) -> None:
    added = await machines.add(setup, acme.ada, ACME, f"  {LAB} ")

    strict, standard = added.commands.strict, added.commands.standard
    begun = f"curl -fsSLo setup.py {APP_URL}/machines/setup.py && sudo python3 setup.py setup "
    assert strict.startswith(f"{begun}--server {FORGEJO_URL} --uuid ")
    assert strict.endswith(" --owner org-acme")
    assert standard == (
        "docker run -it --name unicon-grader --restart unless-stopped -v unicon-cache:/cache "
        "--security-opt seccomp=unconfined --security-opt apparmor=rootlesskit "
        f"--security-opt systempaths=unconfined {STANDARD_IMAGE} {strict.removeprefix(begun)}"
    )
    assert added.token and added.token not in strict + standard
    [before] = await machines.listed(setup, acme.ada, ACME)
    assert (before.id, before.name, before.spec, before.kind) == (added.id, LAB, None, None)

    acme.fake.ci.declare(added.id, labels_of(FAKE_SPEC, org_label(ACME)))
    [after] = await machines.listed(setup, acme.ada, ACME)
    assert (after.online, after.spec, after.kind) == (True, FAKE_SPEC, "strict")


async def test_an_out_of_date_standard_machine_shows_its_update_and_still_counts(
    setup: Setup, acme: Acme
) -> None:
    added = await machines.add(setup, acme.ada, ACME, LAB)
    labels = [*labels_of(FAKE_SPEC, org_label(ACME)), STANDARD]
    ask = Ask(memory_mb=1024, cores=1)

    acme.fake.ci.declare(added.id, labels)
    [current] = await machines.listed(setup, acme.ada, ACME)
    assert (current.kind, current.spec, current.update) == ("standard", FAKE_SPEC, None)
    async with setup.unit_of_work() as ctx:
        assert await machines.fits(ctx, ACME, Pool.THEIRS, ask) is not None

    acme.fake.ci.declare(added.id, [STANDARD, OUTDATED, labels[-2]])
    [old] = await machines.listed(setup, acme.ada, ACME)
    assert (old.kind, old.spec, old.problem) == ("standard", FAKE_SPEC, None)
    assert old.update == (
        "docker rm -f unicon-grader\n"
        "docker run -d --name unicon-grader --restart unless-stopped -v unicon-cache:/cache "
        "--security-opt seccomp=unconfined --security-opt apparmor=rootlesskit "
        f"--security-opt systempaths=unconfined {STANDARD_IMAGE}"
    )
    async with setup.unit_of_work() as ctx:
        assert await machines.fits(ctx, ACME, Pool.THEIRS, ask) is not None
        more = Ask(memory_mb=FAKE_SPEC.memory_mb + 1024, cores=1)
        assert await machines.fits(ctx, ACME, Pool.THEIRS, more) is None


async def test_one_machines_bad_labels_hide_no_other_and_the_list_says_what_is_wrong(
    setup: Setup, acme: Acme
) -> None:
    good, odd = [(await machines.add(setup, acme.ada, ACME, name)).id for name in ("good", "odd")]
    labels = labels_of(FAKE_SPEC, org_label(ACME))
    acme.fake.ci.declare(good, labels)
    acme.fake.ci.declare(odd, [labels[-1].replace("cores8", "cores" + "9" * 5000)])

    listed = await machines.listed(setup, acme.ada, ACME)

    assert [(each.id, each.online, each.spec, each.problem) for each in listed] == [
        (good, True, FAKE_SPEC, None),
        (odd, True, None, UNREADABLE),
    ]
    ask = Ask(memory_mb=1024, cores=1)
    async with setup.unit_of_work() as ctx:
        assert await machines.fits(ctx, ACME, Pool.THEIRS, ask) is not None
    await machines.remove(setup, acme.ada, ACME, good)
    async with setup.unit_of_work() as ctx:
        assert await machines.fits(ctx, ACME, Pool.THEIRS, ask) is None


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

    assert added.commands.strict.endswith("--owner ours")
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

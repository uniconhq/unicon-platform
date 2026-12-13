"""A machine's labels as its setup writes them, the labels a grading asks
for, and when a machine holds them. The examples are the same as deploy's
setup script's test, which writes the labels on a machine."""

import json

import pytest

from forge.domain.grading import RunInput
from forge.domain.ids import OrgId
from forge.domain.machines import (
    OURS,
    Ask,
    Pool,
    Spec,
    holds,
    labels_needed,
    labels_of,
    no_machine,
    org_label,
    spec_of,
)
from forge.testing import EXEC_IMAGE

SMALL = Spec(memory_mb=2900, cores=2, disk_gb=3)


def test_a_machine_carries_every_amount_up_to_its_own_its_owner_and_its_figures() -> None:
    assert labels_of(SMALL, OURS) == [
        "mem-1gb",
        "mem-2gb",
        "cores-1",
        "cores-2",
        "disk-1gb",
        "disk-2gb",
        "disk-3gb",
        "ours",
        "spec-mem2900mb-cores2-disk3gb",
    ]
    assert labels_of(SMALL, org_label(OrgId("acme")))[-2] == "org-acme"


def test_a_grading_asks_for_whole_gigabytes_of_memory_and_no_disk_unless_set() -> None:
    assert labels_needed(Ask(memory_mb=2049, cores=1), Pool.OURS, OrgId("acme")) == (
        "mem-3gb",
        "cores-1",
        "ours",
    )
    assert labels_needed(Ask(memory_mb=100, cores=2, disk_gb=5), Pool.OURS, OrgId("acme")) == (
        "mem-1gb",
        "cores-2",
        "disk-5gb",
        "ours",
    )


@pytest.mark.parametrize(
    ("pool", "owner"), [(Pool.OURS, ("ours",)), (Pool.THEIRS, ("org-acme",)), (Pool.ANY, ())]
)
def test_the_pool_names_the_owner_a_grading_asks_for(pool: Pool, owner: tuple[str, ...]) -> None:
    assert labels_needed(Ask(memory_mb=1024, cores=1), pool, OrgId("acme")) == (
        "mem-1gb",
        "cores-1",
        *owner,
    )


def test_a_machine_holds_a_grading_when_it_has_every_label_asked() -> None:
    small = labels_of(SMALL, OURS)

    assert holds(small, labels_needed(Ask(memory_mb=2048, cores=2), Pool.OURS, OrgId("a")))
    assert holds(small, labels_needed(Ask(memory_mb=2048, cores=2), Pool.ANY, OrgId("a")))
    assert not holds(small, labels_needed(Ask(memory_mb=2049, cores=1), Pool.OURS, OrgId("a")))
    assert not holds(small, labels_needed(Ask(memory_mb=1, cores=1), Pool.THEIRS, OrgId("a")))
    assert not holds(
        small, labels_needed(Ask(memory_mb=1, cores=1, disk_gb=4), Pool.OURS, OrgId("a"))
    )


def test_a_refused_grading_names_what_it_asked() -> None:
    assert no_machine(Ask(memory_mb=9000, cores=2, disk_gb=20)) == (
        "No machine this contest grades on has mem-9gb, cores-2, disk-20gb."
    )


def test_a_run_input_names_its_labels_and_refuses_one_that_is_not_a_label() -> None:
    run = RunInput(["r1"], ["mem-1gb", "org-acme"], {}, {}, EXEC_IMAGE)

    assert json.loads(run.text("", "", ""))["runs_on"] == ["mem-1gb", "org-acme"]
    with pytest.raises(ValueError, match="is not a label"):
        RunInput(["r1"], ["mem-1gb }}"], {}, {}, EXEC_IMAGE).text("", "", "")


def test_a_machines_figures_are_read_back_from_its_showing_label() -> None:
    assert spec_of(labels_of(SMALL, OURS)) == SMALL
    assert spec_of(["mem-1gb", "ours"]) is None

"""A machine's labels as its setup writes them, the labels a grading asks
for, and when a machine holds them. The examples are the same as deploy's
setup script's test, which writes the labels on a machine."""

import json
import uuid
from dataclasses import replace

import pytest

from unicon.domain.grading import PipelineInput
from unicon.domain.ids import OrgId
from unicon.domain.machines import (
    GPU_MEMORY_SLACK_MB,
    OURS,
    UNREADABLE,
    Ask,
    Machine,
    Pool,
    Spec,
    holds,
    labels_needed,
    labels_of,
    no_machine,
    org_label,
    problem_of,
    spec_of,
)
from unicon.testing import EXEC_IMAGE

SMALL = Spec(memory_mb=2900, cores=2, disk_gb=3)
GPU = Spec(memory_mb=2048, cores=1, disk_gb=1, gpus=2, gpu_memory_mb=2900, cuda=3)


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
        "spec-mem2900mb-cores2-disk3gb-gpu0-gpu-mem0mb-cuda0",
    ]
    assert labels_of(SMALL, org_label(OrgId("acme")))[-2] == "org-acme"


def test_a_gpu_machine_carries_its_gpus_their_memory_and_cuda() -> None:
    assert labels_of(GPU, OURS) == [
        "mem-1gb",
        "mem-2gb",
        "cores-1",
        "disk-1gb",
        "gpu-1",
        "gpu-2",
        "gpu-mem-1gb",
        "gpu-mem-2gb",
        "cuda-1",
        "cuda-2",
        "cuda-3",
        "ours",
        "spec-mem2048mb-cores1-disk1gb-gpu2-gpu-mem2900mb-cuda3",
    ]


def test_a_gpu_a_little_short_of_a_whole_gigabyte_counts_as_it() -> None:
    def most(spec: Spec) -> str:
        return [label for label in labels_of(spec, OURS) if label.startswith("gpu-mem-")][-1]

    # A 4 GB card reports 4095 MB, a 24 GB one 24564 MB.
    assert most(replace(GPU, gpu_memory_mb=4095)) == "gpu-mem-4gb"
    assert most(replace(GPU, gpu_memory_mb=24564)) == "gpu-mem-24gb"
    assert most(replace(GPU, gpu_memory_mb=4096 - GPU_MEMORY_SLACK_MB)) == "gpu-mem-4gb"
    assert most(replace(GPU, gpu_memory_mb=4095 - GPU_MEMORY_SLACK_MB)) == "gpu-mem-3gb"
    # Its exact figure is shown as it was measured.
    assert labels_of(replace(GPU, gpu_memory_mb=4095), OURS)[-1].endswith("gpu-mem4095mb-cuda3")
    # A task asking 3500 MB runs on the 4 GB card.
    ask = Ask(memory_mb=1, cores=1, gpus=1, gpu_memory_mb=3500)
    assert holds(
        labels_of(replace(GPU, gpu_memory_mb=4095), OURS),
        labels_needed(ask, Pool.ANY, OrgId("a")),
    )


def test_a_grading_asks_for_gpus_whole_gigabytes_of_their_memory_and_cuda() -> None:
    ask = Ask(memory_mb=1024, cores=1, gpus=1, gpu_memory_mb=2049, cuda=3)

    assert labels_needed(ask, Pool.ANY, OrgId("a")) == (
        "mem-1gb",
        "cores-1",
        "gpu-1",
        "gpu-mem-3gb",
        "cuda-3",
    )
    assert not holds(labels_of(GPU, OURS), labels_needed(ask, Pool.ANY, OrgId("a")))
    assert holds(
        labels_of(GPU, OURS),
        labels_needed(Ask(memory_mb=1, cores=1, gpus=2, cuda=2), Pool.ANY, OrgId("a")),
    )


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
    run = PipelineInput(["r1"], ["mem-1gb", "org-acme"], {}, {}, EXEC_IMAGE)

    assert json.loads(run.text(uuid.uuid4(), "", "", ""))["runs_on"] == ["mem-1gb", "org-acme"]
    with pytest.raises(ValueError, match="is not a label"):
        PipelineInput(["r1"], ["mem-1gb }}"], {}, {}, EXEC_IMAGE).text(uuid.uuid4(), "", "", "")


def test_a_machines_figures_are_read_back_from_its_showing_label() -> None:
    assert spec_of(labels_of(SMALL, OURS)) == SMALL
    assert spec_of(labels_of(GPU, OURS)) == GPU
    assert spec_of(["mem-1gb", "ours"]) is None


def test_a_figure_no_machine_has_is_not_read() -> None:
    shown = labels_of(SMALL, OURS)[-1]

    assert spec_of([shown.replace("mem2900", "mem" + "9" * 5000)]) is None


@pytest.mark.parametrize(
    ("machine", "said"),
    [
        (Machine(1, "a", False, frozenset()), None),
        (Machine(1, "a", True, frozenset(labels_of(SMALL, OURS))), None),
        (Machine(1, "a", True, frozenset({"mem-1gb"})), UNREADABLE),
    ],
    ids=["not-started", "well", "no-figures"],
)
def test_a_machine_whose_labels_do_not_read_says_so(machine: Machine, said: str | None) -> None:
    assert problem_of(machine) == said

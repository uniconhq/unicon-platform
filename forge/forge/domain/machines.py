"""Grading machines as their labels say what they are.

A machine is one computer or VM running one Forgejo runner that does one
job at a time. deploy's setup script measures it and writes its labels,
which the runner sends to Forgejo at every start. Forge reads them back
from Forgejo's runner lists and keeps no machine of its own.

A machine's labels, from the families in `FAMILIES`, the same table as the
setup script's:

- `mem-<n>gb`, `cores-<n>`, `disk-<n>gb`, and on a machine with NVIDIA
  GPUs `gpu-<n>`, `gpu-mem-<n>gb` (the smallest GPU's) and `cuda-<n>` (the
  newest CUDA major its driver runs), one label for every whole amount
  from 1 to what the machine has, so each says "at least", a GPU's memory
  counting as the next whole GB when it is at most `GPU_MEMORY_SLACK_MB`
  short of it;
- its owner: `ours` on the platform's machines, `org-<org>` on an org's;
- one label only for showing, with the exact figures, such as
  `spec-mem7812mb-cores4-disk38gb-gpu1-gpu-mem24564mb-cuda13`.

A grading's jobs ask for the least of each family its steps need
(`RunPlan.ask`) and the owner its contest's pool names (`labels_needed`); a
machine takes them when it holds every one (`holds`).
"""

import math
import re
from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from forge.domain.errors import Conflict, InvalidName
from forge.domain.ids import OrgId

OURS = "ours"
"""The owner label of the platform's own machines."""
SPEC_PREFIX = "spec-"
LABEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
"""A label as a runner declares it."""


@dataclass(frozen=True, slots=True)
class Spec:
    """What a machine has, as its setup measured it."""

    memory_mb: int
    cores: int
    disk_gb: int
    gpus: int = 0
    gpu_memory_mb: int = 0
    cuda: int = 0


@dataclass(frozen=True, slots=True)
class Ask:
    """What a grading's jobs need of a machine, at least: memory in MB,
    cores, disk in GB, GPUs, each GPU's memory in MB, and a CUDA major;
    none of the last four when they need none."""

    memory_mb: int
    cores: int
    disk_gb: int | None = None
    gpus: int | None = None
    gpu_memory_mb: int | None = None
    cuda: int | None = None


@dataclass(frozen=True, slots=True)
class Family:
    """One kind of label, read from the `Spec` and `Ask` field `field`
    holds in `exact`'s unit: its name and unit, and the `step` of that
    unit one label's amount is."""

    name: str
    unit: str
    field: str
    exact: str
    step: int = 1
    slack: int = 0
    """How far short of a whole step, in `exact`'s unit, a machine's figure
    may be and still count as that step."""

    def label(self, amount: int) -> str:
        return f"{self.name}-{amount}{self.unit}"

    def has(self, spec: Spec) -> int:
        return (int(getattr(spec, self.field)) + self.slack) // self.step

    def asks(self, ask: Ask) -> int | None:
        value = getattr(ask, self.field)
        return None if value is None else max(1, math.ceil(value / self.step))


GPU_MEMORY_SLACK_MB = 64
"""A GPU's memory counts as the next whole GB when it is at most this short
of it: a card reports a little under its size, 4095 MB for a 4 GB card and
24564 MB for a 24 GB one, and would otherwise be labelled a GB smaller."""
FAMILIES = (
    Family("mem", "gb", "memory_mb", "mb", 1024),
    Family("cores", "", "cores", ""),
    Family("disk", "gb", "disk_gb", "gb"),
    Family("gpu", "", "gpus", ""),
    Family("gpu-mem", "gb", "gpu_memory_mb", "mb", 1024, GPU_MEMORY_SLACK_MB),
    Family("cuda", "", "cuda", ""),
)
SPEC_LABEL = re.compile(
    SPEC_PREFIX + "-".join(rf"{family.name}(\d+){family.exact}" for family in FAMILIES)
)


class Pool(StrEnum):
    """Where a contest's gradings run: on the platform's machines, on its
    org's own, or on any of either."""

    OURS = "ours"
    THEIRS = "theirs"
    ANY = "any"


POOL_NAMES = {
    Pool.OURS: "Our machines (Unicon)",
    Pool.THEIRS: "Your org's machines",
    Pool.ANY: "Any",
}
"""Each pool as the contest's settings offer it."""


@dataclass(frozen=True, slots=True)
class Machine:
    """A runner as Forgejo lists it: its id, name, whether it is online, and
    the labels it declared at its last start, none before its first."""

    id: int
    name: str
    online: bool
    labels: frozenset[str]


@dataclass(frozen=True, slots=True)
class Registration:
    """A runner Forgejo made: its id, and the uuid and token it starts with."""

    id: int
    uuid: str
    token: str


SETUP_PATH = "/machines/setup.py"
"""Where the platform serves the setup script, beside its own pages."""
NAME_MAX = 60
"""The most characters of a machine's name, well within the 255 Forgejo's
column holds."""


def checked_name(name: str, taken: Collection[str]) -> str:
    """A machine's name, trimmed, such as `Lab PC 3 (RTX 4090)`.
    `InvalidName` when it is empty, too long, or holds a character that is
    not printable; `Conflict` when a name in `taken` is the same, ignoring
    case. Forgejo takes any name and sets it only when the runner is made.
    """
    trimmed = name.strip()
    if not trimmed:
        raise InvalidName("Give the machine a name.")
    if len(trimmed) > NAME_MAX:
        raise InvalidName(
            f"A machine's name can be at most {NAME_MAX} characters. Choose a shorter one."
        )
    if not trimmed.isprintable():
        raise InvalidName(
            "A machine's name can hold only characters that can be printed. Remove the others."
        )
    if trimmed.lower() in {each.lower() for each in taken}:
        raise Conflict(f"There is already a machine called {trimmed}. Choose another name.")
    return trimmed


def spec_of(labels: Collection[str]) -> Spec | None:
    """What a machine has, read from its showing label; none before its
    first start."""
    for label in labels:
        if found := SPEC_LABEL.fullmatch(label):
            return Spec(**{f.field: int(n) for f, n in zip(FAMILIES, found.groups(), strict=True)})
    return None


def setup_command(platform: str, server: str, uuid: str, owner: str) -> str:
    """The one line that sets up a machine as the runner `uuid`, reaching
    Forgejo at `server` and labelled `owner`. The script asks for the
    runner's token, so the token is in neither the shell's history nor `ps`."""
    return (
        f"curl -fsSLo setup.py {platform.rstrip('/')}{SETUP_PATH} && "
        f"sudo python3 setup.py setup --server {server.rstrip('/')} --uuid {uuid} --owner {owner}"
    )


def org_label(org: OrgId) -> str:
    """The owner label of `org`'s machines."""
    return f"org-{org}"


def labels_of(spec: Spec, owner: str) -> list[str]:
    """Every label a machine of `spec` owned by `owner` carries, as its
    setup writes them."""
    found = [family.label(n) for family in FAMILIES for n in range(1, family.has(spec) + 1)]
    shown = "-".join(
        f"{family.name}{getattr(spec, family.field)}{family.exact}" for family in FAMILIES
    )
    return [*found, owner, SPEC_PREFIX + shown]


def asked(ask: Ask) -> list[str]:
    """The family labels `ask` asks for."""
    return [family.label(n) for family in FAMILIES if (n := family.asks(ask)) is not None]


def labels_needed(ask: Ask, pool: Pool, org: OrgId) -> tuple[str, ...]:
    """The labels a job asking `ask` in `org`'s contest of `pool` runs on."""
    found = asked(ask)
    if pool is Pool.OURS:
        found.append(OURS)
    elif pool is Pool.THEIRS:
        found.append(org_label(org))
    return tuple(found)


def asked_words(ask: Ask) -> str:
    """The family labels `ask` asks for, in words: `mem-3gb, cores-2`."""
    return ", ".join(asked(ask))


def no_machine(ask: Ask) -> str:
    """Why a grading asking `ask` was refused at its start."""
    return f"No machine this contest grades on has {asked_words(ask)}."


def holds(labels: Collection[str], needed: Collection[str]) -> bool:
    """Whether a runner with `labels` takes a job asking `needed`: it has
    every one, as Forgejo matches a job's `runs-on`."""
    return set(needed) <= set(labels)

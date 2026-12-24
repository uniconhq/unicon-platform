"""Grading machines as their labels say what they are.

Unicon reads the labels back from Forgejo's runner lists and keeps no machine
of its own. `FAMILIES` is the same table as deploy's setup script's: one label
for every whole amount from 1 to what the machine has, so each says "at least".
"""

import math
import re
from collections.abc import Collection
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from unicon.domain.errors import Conflict, InvalidName
from unicon.domain.ids import OrgId

OURS = "ours"
SPEC_PREFIX = "spec-"
STANDARD = "standard"
OUTDATED = "outdated"
"""On a Standard machine whose exec is not the one that grades; it has no
label a job asks for."""
MachineKind = Literal["standard", "strict"]
"""How a machine was set up: `standard` in one container that also runs its
jobs, `strict` by the setup script, with a container for each job."""
LABEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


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
    """What a grading's jobs need of a machine, at least; disk is none when
    they need no disk, and GPUs, their memory and CUDA when they need no GPU."""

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
    SPEC_PREFIX + "-".join(rf"{family.name}(\d{{1,9}}){family.exact}" for family in FAMILIES)
)
UNREADABLE = (
    "This machine's labels do not say what it has in a way Unicon can read. Remove it and add "
    "it again."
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


@dataclass(frozen=True, slots=True)
class Machine:
    """A runner as Forgejo lists it; labels are the ones it declared at its
    last start, none before its first."""

    id: int
    name: str
    online: bool
    labels: frozenset[str]


@dataclass(frozen=True, slots=True)
class Registration:
    """A runner Forgejo made, with the uuid and token it starts with."""

    id: int
    uuid: str
    token: str


SETUP_PATH = "/machines/setup.py"
NAME_MAX = 60
"""Well within the 255 Forgejo's column holds."""


def checked_name(name: str, taken: Collection[str]) -> str:
    """A machine's name, trimmed. `Conflict` when a name in `taken` is the
    same, ignoring case. Forgejo takes any name and sets it only when the
    runner is made.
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


def problem_of(machine: Machine) -> str | None:
    """Why it is not known what a machine that has started has, in words."""
    return UNREADABLE if machine.labels and spec_of(machine.labels) is None else None


def kind_of(labels: Collection[str]) -> MachineKind | None:
    """None before the machine's first start."""
    if not labels:
        return None
    return "standard" if STANDARD in labels else "strict"


@dataclass(frozen=True, slots=True)
class SetupCommands:
    """The line that sets a machine up each way. Each asks for the runner's
    token, so the token is in neither the shell's history nor `ps`."""

    standard: str
    strict: str


CONTAINER_NAME = "unicon-grader"
CONTAINER_FLAGS = (
    f"--name {CONTAINER_NAME} --restart unless-stopped -v unicon-cache:/cache "
    "--security-opt seccomp=unconfined --security-opt apparmor=rootlesskit "
    "--security-opt systempaths=unconfined"
)


def setup_commands(
    platform: str, server: str, uuid: str, owner: str, standard_image: str
) -> SetupCommands:
    given = f"--server {server.rstrip('/')} --uuid {uuid} --owner {owner}"
    return SetupCommands(
        standard=f"docker run -it {CONTAINER_FLAGS} {standard_image} {given}",
        strict=f"curl -fsSLo setup.py {platform.rstrip('/')}{SETUP_PATH} && "
        f"sudo python3 setup.py setup {given}",
    )


def update_commands(labels: Collection[str], standard_image: str) -> str | None:
    """The lines that bring an out-of-date Standard machine up to date; it
    keeps its runner, so they name none. None for any other machine."""
    if OUTDATED not in labels:
        return None
    return f"docker rm -f {CONTAINER_NAME}\ndocker run -d {CONTAINER_FLAGS} {standard_image}"


def org_label(org: OrgId) -> str:
    return f"org-{org}"


def labels_of(spec: Spec, owner: str) -> list[str]:
    """Every label a machine carries, as its setup writes them."""
    found = [family.label(n) for family in FAMILIES for n in range(1, family.has(spec) + 1)]
    shown = "-".join(
        f"{family.name}{getattr(spec, family.field)}{family.exact}" for family in FAMILIES
    )
    return [*found, owner, SPEC_PREFIX + shown]


def once_updated(machine: Machine, owner: str) -> Machine:
    """An out-of-date machine with the labels its update gives it back, any
    other as it is."""
    spec = spec_of(machine.labels)
    if OUTDATED not in machine.labels or spec is None:
        return machine
    return replace(machine, labels=frozenset([*labels_of(spec, owner), STANDARD]))


def asked(ask: Ask) -> list[str]:
    return [family.label(n) for family in FAMILIES if (n := family.asks(ask)) is not None]


def labels_needed(ask: Ask, pool: Pool, org: OrgId) -> tuple[str, ...]:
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

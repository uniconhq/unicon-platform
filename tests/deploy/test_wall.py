"""The grading machine's wall (`machine/setup.py`), loaded into a real
nftables on one container and tried against another over IPv4 and IPv6. The
throwaway user reaches Forgejo's address and port alone, and nobody else on
the machine is held."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from tests.deploy.test_grading_machine import machine

__all__ = ["machine"]

WALL = Path(__file__).resolve().parent / "wall"
GRADER = 1001
OTHER = 1002
FORGEJO, ELSEWHERE = 8001, 8002
"""The two ports the other container answers on. The wall lets the throwaway
user reach the first."""
OPEN = "open sent"
HELD = "ECONNREFUSED EPERM"


def docker(*arguments: str, given: str | None = None) -> str:
    done = subprocess.run(
        ["docker", *arguments], input=given, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@dataclass(frozen=True)
class Machine:
    name: str
    addresses: dict[str, str]
    """The other container's address in each family."""

    def load(self, rules: str) -> None:
        """The machine forgets where its neighbours are, as after a while,
        so the next packet to one looks for it again."""
        docker("exec", "--interactive", self.name, "nft", "-f", "-", given=rules)
        for family in ("-4", "-6"):
            docker("exec", self.name, "ip", family, "neigh", "flush", "all")

    def reach(self, user: int, address: str) -> list[str]:
        """What `user` gets at Forgejo's port and at the other one."""
        command = ("python3", "/reach.py", address, str(FORGEJO), str(ELSEWHERE))
        said = docker("exec", "--user", str(user), self.name, *command)
        return said.splitlines()


@pytest.fixture(scope="module")
def walled() -> Iterator[Machine]:
    if (
        shutil.which("docker") is None
        or subprocess.run(["docker", "info"], capture_output=True).returncode
    ):
        assert "CI" not in os.environ, "Docker does not answer"
        pytest.skip("the wall is tried in Docker, which does not answer")
    name = f"deploy-test-wall-{os.getpid()}"
    peer = f"{name}-peer"
    image = docker("build", "--quiet", "--tag", name, str(WALL)).strip()
    try:
        docker("network", "create", "--ipv6", name)
        run = ("run", "--detach", "--rm", "--network", name)
        docker(*run, "--name", peer, image, "python3", "/reach.py", "listen")
        docker(*run, "--name", name, "--cap-add", "NET_ADMIN", image)
        _wait(name, peer)
        found = docker(
            "inspect",
            "--format",
            "{{range .NetworkSettings.Networks}}"
            "{{.IPAddress}} {{.GlobalIPv6Address}}{{end}}",
            peer,
        )
        yield Machine(name, dict(zip(("ip", "ip6"), found.split(), strict=True)))
    finally:
        for made in (("rm", "--force", name, peer), ("network", "rm", name)):
            subprocess.run(["docker", *made], capture_output=True)
        subprocess.run(["docker", "image", "rm", name], capture_output=True)


def _wait(name: str, peer: str) -> None:
    """Until the other container listens and the machine's own IPv6 address
    is settled: before that, the kernel's lookups get past any wall."""
    deadline = time.monotonic() + 30
    unsettled = ("exec", name, "ip", "-6", "address", "show", "tentative")
    while "listening" not in docker("logs", peer) or docker(*unsettled).strip():
        assert time.monotonic() < deadline, "the containers did not start"
        time.sleep(0.2)


@pytest.mark.parametrize("family", ["ip", "ip6"])
def test_the_wall_holds_the_throwaway_user_and_nobody_else(
    machine: ModuleType, walled: Machine, family: str
) -> None:
    forgejo = walled.addresses[family]
    [other] = set(walled.addresses.values()) - {forgejo}
    walled.load(machine.wall_table(GRADER, [machine.Target(forgejo, FORGEJO)]))

    for user in (0, OTHER):
        assert walled.reach(user, forgejo) == [OPEN, OPEN]
        assert walled.reach(user, other) == [OPEN, OPEN]
    # Over TCP alone: a UDP packet to Forgejo's own port is held.
    assert walled.reach(GRADER, forgejo) == ["open EPERM", HELD]
    assert walled.reach(GRADER, other) == [HELD, HELD]

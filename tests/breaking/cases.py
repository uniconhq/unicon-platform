"""What is broken, when, for how long, and how it is put back."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from tests.crowd import server
from tests.e2e.standard import Machine

SPREAD = 40.0
"""Seconds over which everyone submits."""
WAITED = 180.0
"""Seconds to wait for a grading to break something under."""
LEFT_FREE = 20 * 1024
"""Kilobytes a full disk still has."""
RUNNING = 6
"""Forgejo's number for it (`models/actions/status.go`)."""

Machines = list[Machine]


@dataclass(frozen=True)
class Broken:
    put_back: Callable[[], object]
    said: str = ""
    """What `deploy/scripts/check-site.py` must say meanwhile."""


@dataclass(frozen=True)
class Case:
    what: str
    when: Callable[[], None] | None
    """Returns at the moment to break it; none is before anyone submits."""
    how: Callable[[Machines], Broken]
    seconds: float | None = 30
    """How long it stays broken; none is until everything is graded."""


def any_moment() -> None:
    time.sleep(random.uniform(3, SPREAD))


def as_one_is(*statuses: str, within: float = 3) -> Callable[[], None]:
    def wait() -> None:
        asked = (
            "select 1 as one from gradings "
            f"where status in {server.one_of(statuses)} limit 1"
        )
        deadline = time.monotonic() + WAITED
        while not server.rows(asked):
            assert time.monotonic() < deadline, f"no grading was {statuses}"
        time.sleep(random.uniform(0, within))

    return wait


def nothing(_: Machines) -> Broken:
    return Broken(lambda: None)


def down(how: str, service: str, said: str) -> Callable[[Machines], Broken]:
    """`how` is Docker's word: `kill` gives it no time to finish, `stop` does."""

    def broken(_: Machines) -> Broken:
        name = server.compose("ps", "--quiet", service).strip()
        server.run("docker", how, name)
        return Broken(lambda: server.run("docker", "start", name), said)

    return broken


def restarted_postgres(_: Machines) -> Broken:
    name = server.compose("ps", "--quiet", "postgres").strip()
    server.run("docker", "restart", name)
    return Broken(lambda: None)


def killed_machine(machines: Machines) -> Broken:
    name = _one_that_grades(machines).name
    server.run("docker", "kill", name)
    return Broken(lambda: server.run("docker", "start", name), f"{name} is offline")


def cut_off_machine(machines: Machines) -> Broken:
    machine = _one_that_grades(machines)
    network, cut = ("docker", "network"), (machine.network, machine.name)
    server.run(*network, "disconnect", *cut)
    return Broken(
        lambda: server.run(*network, "connect", *cut), f"{machine.name} is offline"
    )


def _one_that_grades(machines: Machines) -> Machine:
    """Or any, when none does."""
    asked = (
        "select r.name from action_task t join action_runner r on r.id = t.runner_id "
        f"where t.status = {RUNNING}"
    )
    busy = {each["name"] for each in server.rows(asked, "forgejo")}
    return next((each for each in machines if each.name in busy), machines[0])


def full_disk(_: Machines) -> Broken:
    assert not server.on_desktop(), (
        "Docker Desktop has one disk for every project on this computer: run this "
        "case where the site has a virtual machine of its own"
    )
    image = server.compose("images", "--quiet", "postgres").strip()
    volume = f"{server.project()}-full"
    free = "$(df -k /full | awk 'END { print $4 }')"
    server.run(
        *("docker", "run", "--rm", "--user=root", "--entrypoint=sh"),
        *(f"--volume={volume}:/full", image, "-euc"),
        f"fallocate -l $(( ({free} - {LEFT_FREE}) * 1024 )) /full/file",
    )
    return Broken(lambda: server.run("docker", "volume", "rm", volume), "% full")


def whole_server(machines: Machines) -> Broken:
    """Every container at once, and back in no order, as when the power goes."""
    names = server.compose("ps", "--quiet").split()
    names += [each.name for each in machines]
    server.run("docker", "kill", *names)
    return Broken(lambda: server.run("docker", "start", *names))


def restarted_docker(_: Machines) -> Broken:
    """What Docker starts again by itself is all there is: nothing puts it back."""
    others = server.others()
    assert not others, f"other sites run on this Docker: {', '.join(others)}"
    if server.on_desktop():
        server.run("docker", "desktop", "restart")
    else:
        server.run("sudo", "systemctl", "restart", "docker")
    return Broken(lambda: None)


CASES = {
    "nothing": Case("nothing, to compare with", any_moment, nothing),
    "backend-submits": Case(
        "Unicon's backend is killed during submits",
        any_moment,
        down("kill", "backend", "Unicon is stopped"),
    ),
    "backend-gradings": Case(
        "Unicon's backend is killed while gradings start",
        as_one_is("queued", "dispatched"),
        down("kill", "backend", "Unicon is stopped"),
    ),
    "forgejo": Case(
        "Forgejo is stopped for five minutes, during submits and gradings",
        as_one_is("running"),
        down("stop", "forgejo", "Forgejo is stopped"),
        seconds=300,
    ),
    "postgres": Case(
        "Postgres is restarted during submits", any_moment, restarted_postgres
    ),
    "garage-uploads": Case(
        "Garage is stopped during uploads",
        any_moment,
        down("stop", "garage", "File storage is stopped"),
    ),
    "garage-results": Case(
        "Garage is stopped while a grading runs, and is not there for its result",
        as_one_is("running"),
        down("stop", "garage", "File storage is stopped"),
        seconds=60,
    ),
    "machine-before": Case(
        "a machine loses power before a grading starts", None, killed_machine, None
    ),
    "machine-halfway": Case(
        "a machine loses power halfway through a grading",
        as_one_is("running"),
        killed_machine,
        None,
    ),
    "network": Case(
        "a machine's network is cut for two minutes halfway through a grading",
        as_one_is("running"),
        cut_off_machine,
        seconds=120,
    ),
    "disk": Case("the server's disk is full during uploads", any_moment, full_disk),
    "server": Case("the whole server restarts", any_moment, whole_server),
    "docker": Case(
        "Docker itself restarts while a grading runs, and nobody starts anything",
        as_one_is("running", within=0),
        restarted_docker,
        seconds=0,
    ),
}

"""Start a Standard grading machine: the runner and exec in one container.

    docker run -it ... <image> --server URL --uuid UUID --owner LABEL

The first start checks the sandbox, asks for the runner's token, keeps it in
the cache volume and ends, which gives the terminal back. Docker's restart
policy then starts the container again, and it takes gradings.
"""

from __future__ import annotations

import argparse
import fcntl
import getpass
import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from http import HTTPStatus
from pathlib import Path
from typing import IO

import setup

CACHE = Path("/cache")
KEPT = CACHE / "machine.json"
"""In the volume, so an updated container is the same machine. Only root reads
it, and no box sees the volume."""
IN_USE = CACHE / "machine.lock"
"""Held as long as a container runs, so two on one volume are never one runner."""
HOME = Path("/run/unicon-runner")
WORK = HOME / "work"
"""The runner's folder for its jobs and for the actions they use."""
JOB = "*/hostexecutor"
"""What it holds of a job, only while the job runs."""
CONFIG = HOME / "config.json"
STARTED = HOME / "started"
"""There once the container has started, so only its first start asks for the
token: nobody is at the terminal of a later one."""
CGROUP = Path("/sys/fs/cgroup")
UID_MAP = Path("/proc/self/uid_map")
TRY_AGAIN = (
    "To try again, remove this container with `docker rm -f unicon-grader`, then paste "
    'the line "Add machine" shows'
)
SELF_TEST_MB = 512
LEAST_DISK_GB = 20
ASK_EVERY = 60
STOP_SECONDS = 8
"""Within the 10 Docker gives a container it stops."""
NO_ANSWER = (OSError, ValueError, http.client.HTTPException)
REMOVED = b"unregistered runner"
"""In what the runner logs each time it asks Forgejo for work once the machine was
removed there. It would ask for ever."""


@dataclass(frozen=True)
class Machine:
    server: str
    uuid: str
    owner: str
    token: str

    @property
    def exec_url(self) -> str:
        return f"{self.server.rstrip('/')}/-/exec-image"


class CannotStart(Exception):
    """Why this container does not grade, in one sentence."""


class Stopped(Exception):
    """Docker asked the container to stop."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="unicon-grader")
    parser.add_argument("--server", help="Forgejo's URL")
    parser.add_argument("--uuid", help="the runner's uuid")
    parser.add_argument("--owner", help="the runner's owner label")
    parser.add_argument("--disk", type=int, help="the GB of disk it may use")
    options = parser.parse_args(argv)
    try:
        check_root()
        first = not STARTED.exists()
        HOME.mkdir(mode=0o700, exist_ok=True)
        STARTED.touch()
        check_sandbox()
        held = take_volume()
        spec, cap = measured(options.disk)
        machine = kept()
        if machine and options.uuid not in {None, machine.uuid}:
            machine = None
        if first and options.uuid:
            keep(given(options, machine.token if machine else None))
            print(
                "This machine is set up and now runs in the background. It is online "
                "on the Machines page within a minute; if not, see `docker logs "
                "unicon-grader`."
            )
            return 0
        if machine is None:
            raise CannotStart(f"This machine is not set up. {TRY_AGAIN}")
        with held:
            return serve(machine, spec, cap)
    except CannotStart as error:
        print(f"{error}.", file=sys.stderr)
        return 1


def check_root() -> None:
    """The container starts with `systempaths=unconfined`, so the computer's
    own root could change the computer through `/proc`. Nothing here runs as
    it: the image starts this script through exec's `box-namespace`."""
    outside = UID_MAP.read_text().split()[1]
    if outside == "0":
        raise CannotStart(
            "This container's root is the computer's own: start it as its image "
            "does, through `box-namespace`"
        )


def check_sandbox() -> None:
    release = os.uname().release
    if setup.kernel_version(release) < setup.OLDEST_KERNEL:
        raise CannotStart(
            f"The sandbox cannot start: the kernel is {release}, and grading needs "
            "Linux 5.19 or newer"
        )
    tested = subprocess.run(
        ["exec", "--self-test"],
        env=os.environ
        | {
            "UNICON_BOX_USERS": setup.BOX_USERS,
            "UNICON_STEP_MEMORY_MB": str(SELF_TEST_MB),
        },
    )
    if tested.returncode != 0:
        raise SystemExit(tested.returncode)


def kept() -> Machine | None:
    return Machine(**json.loads(KEPT.read_text())) if KEPT.exists() else None


def take_volume() -> IO[str]:
    held = IN_USE.open("w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise CannotStart(
            "Another container already grades from this cache volume, and one computer "
            "needs one grading machine: remove this container"
        ) from None
    return held


def given(options: argparse.Namespace, token: str | None) -> Machine:
    """The machine the line names. Its token is asked for, but where the volume
    kept one Forgejo still knows."""
    while True:
        if token is not None:
            machine = Machine(options.server, options.uuid, options.owner, token)
            if knows(machine):
                return machine
            print("Forgejo does not know this token. Copy it again from Unicon.")
        try:
            token = getpass.getpass("The machine's token, as Unicon showed it: ")
        except (EOFError, KeyboardInterrupt):
            raise CannotStart(f"No token was given. {TRY_AGAIN}") from None
        token = token.strip()


def knows(machine: Machine) -> bool:
    """Ask Forgejo as the runner does when it starts."""
    request = urllib.request.Request(
        f"{machine.server.rstrip('/')}/api/actions/runner.v1.RunnerService/Declare",
        data=json.dumps({"labels": []}).encode(),
        headers={
            "Content-Type": "application/json",
            "x-runner-uuid": machine.uuid,
            "x-runner-token": machine.token,
        },
    )
    try:
        urllib.request.urlopen(request, timeout=10).close()
    except urllib.error.HTTPError as error:
        if error.code == HTTPStatus.UNAUTHORIZED:
            return False
        raise CannotStart(f"{machine.server} answered {error}. {TRY_AGAIN}") from error
    except NO_ANSWER as error:
        raise CannotStart(
            f"{machine.server} does not answer: {error}. {TRY_AGAIN}"
        ) from error
    return True


def keep(machine: Machine) -> None:
    setup.write(KEPT, json.dumps(asdict(machine)), 0o600)


def graded_by(machine: Machine) -> str:
    """The exec image the site grades with, as its jobs name it."""
    try:
        with urllib.request.urlopen(machine.exec_url, timeout=10) as answer:
            return str(answer.read().decode()).strip()
    except NO_ANSWER as error:
        raise CannotStart(f"{machine.exec_url} does not answer: {error}") from error


def measured(disk_gb: int | None = None) -> tuple[setup.Spec, int]:
    """What the container leaves for jobs, and the package cache's cap, within
    `disk_gb`. Docker Desktop's disk is a file that says it is 1 TB, whatever
    the computer has free, so only a person can tell."""
    if disk_gb is not None and disk_gb < LEAST_DISK_GB:
        raise CannotStart(f"A grading machine needs `--disk` {LEAST_DISK_GB} or more")
    memory = setup.memory_total()
    held = (CGROUP / "memory.max").read_text().strip()
    if held != "max":
        memory = min(memory, int(held))
    cores = os.process_cpu_count() or 1
    quota, period = (CGROUP / "cpu.max").read_text().split()
    if quota != "max":
        cores = min(cores, max(1, int(quota) // int(period)))
    disk = shutil.disk_usage(CACHE)
    cached = setup.used(CACHE)
    total = min(disk.total, disk_gb * 2**30) if disk_gb else disk.total
    free = min(disk.free, total - cached)
    spec = setup.measured(memory // 2**20, cores, free, total, cached)
    if spec.memory_mb < 1024:
        raise CannotStart(
            f"This container has {memory // 2**20} MB of memory, and a grading machine "
            "needs at least 2 GB of memory, of which 1 GB is for jobs"
        )
    return spec, setup.cache_cap(total)


def labels(spec: setup.Spec, owner: str, *, current: bool) -> list[str]:
    """Those of Unicon's table (backend/unicon/domain/machines.py). A machine whose exec
    is not the one that grades has none a job asks for."""
    *asked_for, shown = setup.label_names(spec, owner)
    return (
        [*asked_for, shown, "standard"] if current else [shown, "standard", "outdated"]
    )


def runner_config(machine: Machine, image: str, spec: setup.Spec, cap: int) -> str:
    """Each job runs in this container. One that names the exec image it holds,
    `UNICON_EXEC_IMAGE`, asks for no container of its own."""
    document = {
        "log": {"level": "info"},
        "runner": {
            "capacity": 1,
            # A step often takes about 2 seconds, the runner's own interval, and
            # one a little longer waits for the ask after the next.
            "fetch_interval": "1s",
            "timeout": f"{setup.RUNNER_TIMEOUT}s",
            "envs": {
                "UNICON_BOX_USERS": setup.BOX_USERS,
                "UNICON_CACHE_CAP_BYTES": str(cap),
                "UNICON_EXEC_IMAGE": image,
            },
        },
        "cache": {"enabled": False},
        "container": {"docker_host": "-"},
        "host": {"workdir_parent": str(WORK)},
        "server": {
            "connections": {
                "forgejo": {
                    "url": machine.server,
                    "uuid": machine.uuid,
                    "token": machine.token,
                    "labels": [
                        f"{label}:host"
                        for label in labels(spec, machine.owner, current=holds(image))
                    ],
                }
            }
        },
    }
    return json.dumps(document, indent=2) + "\n"


def holds(image: str) -> bool:
    return image.rpartition("@")[2] == os.environ["UNICON_EXEC_DIGEST"]


def serve(machine: Machine, spec: setup.Spec, cap: int) -> int:
    """Run the runner until Docker stops the container. When the site's exec
    changes, the runner starts again with the labels that say so, once it has
    no job."""
    signal.signal(signal.SIGTERM, stop)
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir()
    runner: subprocess.Popen[bytes] | None = None
    running = ""
    try:
        while True:
            try:
                image = graded_by(machine)
            except CannotStart as error:
                print(f"{error}. Asking again in a minute.", file=sys.stderr)
                image = running
            if image != running and not any(WORK.glob(JOB)):
                end(runner)
                if not holds(image):
                    print(
                        "This machine is out of date and takes no gradings. The "
                        "Machines page shows how to update it."
                    )
                setup.write(CONFIG, runner_config(machine, image, spec, cap), 0o600)
                runner = subprocess.Popen(
                    ["forgejo-runner", "daemon", "--config", str(CONFIG)],
                    env=os.environ | {"HOME": str(HOME)},
                    stderr=subprocess.PIPE,
                )
                threading.Thread(target=follow, args=(runner,), daemon=True).start()
                running = image
            wait(runner)
    except Stopped:
        end(runner)
        return 0


def follow(runner: subprocess.Popen[bytes]) -> None:
    """Pass on what the runner logs, and end it once its machine was removed."""
    assert runner.stderr is not None
    for line in runner.stderr:
        os.write(2, line)
        if REMOVED in line:
            runner.terminate()


def stop(*_: object) -> None:
    raise Stopped


def wait(runner: subprocess.Popen[bytes] | None) -> None:
    """Until it is time to ask again. This is the container's first process, so
    a program a killed job left is its to collect once it ends."""
    for _ in range(ASK_EVERY):
        time.sleep(1)
        while runner and (
            ended := os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        ):
            if ended.si_pid == runner.pid:
                raise CannotStart(
                    "The runner ended. If this machine was removed on the Machines "
                    "page, remove it here too: `docker rm -f unicon-grader`"
                )
            os.waitpid(ended.si_pid, 0)


def end(runner: subprocess.Popen[bytes] | None) -> None:
    """The runner tells Forgejo a job it was running failed."""
    if runner is not None:
        runner.terminate()
        runner.wait(STOP_SECONDS)


if __name__ == "__main__":
    sys.exit(main())

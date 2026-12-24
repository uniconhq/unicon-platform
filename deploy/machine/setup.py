#!/usr/bin/env python3
"""Make a Linux machine or VM one grading machine of Unicon, and check it.
It stays within Python 3.12's standard library, the one Ubuntu 24.04 ships.

    sudo python3 setup.py setup --server URL --uuid UUID --owner LABEL
    sudo python3 setup.py self-test
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    import pwd

SELF_TEST_IMAGE = (
    "docker.io/library/python:3.14-slim"
    "@sha256:cad9a2c871761c413caa6fdd6441c783451e740a48aaeba60ae62a8b53525ef6"
)
"""exec's own base image."""
RUNNER_IMAGE = (
    "data.forgejo.org/forgejo/runner:13.2.1"
    "@sha256:568cea8c15ddc01fc8f330124892f572af7db37fa28344a2c1914405793bf61d"
)
RUNNER_IN_IMAGE = "/bin/forgejo-runner"

GRADER_USER = "unicon-grader"
"""The throwaway user: its rootless Docker runs every job, behind the wall."""
RUNNER_USER = "unicon-runner"
SYSTEM_MB = 1024
"""What the machine keeps of its memory for the system and the runner."""
SYSTEM_DISK_GB = 10
"""What the machine keeps free of the disk under Docker's data root."""
CACHE_SHARE = 4
"""The package cache's cap is this share of the filesystem under Docker's
data root, past which exec evicts the least recently used."""
BOX_USERS = "10000-10099"
LOG_OPTS = {"max-size": "10m", "max-file": "2"}
# Below Forgejo's ENDLESS_TASK_TIMEOUT (3 h).
RUNNER_TIMEOUT = 60 * 60

DELEGATED = ("cpu", "cpuset", "io", "memory", "pids")
WALL_TABLE = "unicon-wall"
NOWHERE = "192.0.2.1"
CACHE_VOLUME = "unicon-cache"
UNICON = Path("/etc/unicon")
WALL_FILE = UNICON / "wall.nft"
TOLD = UNICON / "machine.json"
"""What setup was told, which the self-test reads again."""
SOCKET_DIRECTORY = Path("/run/unicon-docker")
DAEMON_SOCKET = SOCKET_DIRECTORY / "docker.sock"
"""The daemon's socket the runner reaches."""
SOCKET_TMPFILES = Path("/etc/tmpfiles.d/unicon-docker.conf")
DAEMON_UNIT = "unicon-docker.service"
RUNNER_BINARY = Path("/usr/local/bin/forgejo-runner")
RUNNER_STATE = Path("/var/lib/unicon-runner")
RUNNER_CONFIG = RUNNER_STATE / "config.yml"
UNITS = Path("/etc/systemd/system")
RUNNER_UNIT = "unicon-runner.service"
PRUNE_UNIT = "unicon-prune"
CGROUP_UNIT = UNITS / "unicon-cgroup.service"
HOSTS = Path("/etc/hosts")
CGROUP = Path("/sys/fs/cgroup")
MOUNTINFO = Path("/proc/self/mountinfo")
ONLINE_CPUS = Path("/sys/devices/system/cpu/online")
LOCAL_EVENTS = "memory_localevents"
ROOT_DOCKER = ("docker.socket", "docker.service")
NVIDIA_DRIVER = Path("/proc/driver/nvidia/version")
"""There when NVIDIA's driver is loaded, so the machine has a GPU."""
CDI_SPEC = Path("/etc/cdi/nvidia.yaml")
"""NVIDIA's CDI spec, in `/etc`, which outlives a reboot, so it is there
when the rootless daemon starts; `/run` is wiped at boot."""
CDI_REFRESH = "nvidia-cdi-refresh.service"
"""The toolkit's service that writes the spec at boot and on each driver
change."""
CDI_REFRESH_ENV = Path("/etc/nvidia-container-toolkit/nvidia-cdi-refresh.env")
GPU_DEVICE = "nvidia.com/gpu=all"
"""Every GPU, as the toolkit's CDI spec names them."""
GPU_MEASURE = """
import ctypes, json
cuda = ctypes.CDLL("libcuda.so.1")
def call(name, *arguments):
    code = getattr(cuda, name)(*arguments)
    if code:
        raise SystemExit(f"{name} failed with CUDA error {code}")
call("cuInit", 0)
version, count = ctypes.c_int(), ctypes.c_int()
call("cuDriverGetVersion", ctypes.byref(version))
call("cuDeviceGetCount", ctypes.byref(count))
memory = []
for ordinal in range(count.value):
    device, total = ctypes.c_int(), ctypes.c_size_t()
    call("cuDeviceGet", ctypes.byref(device), ordinal)
    call("cuDeviceTotalMem_v2", ctypes.byref(total), device)
    memory.append(total.value // 2**20)
gpus = {"gpus": len(memory), "gpu_memory_mb": min(memory, default=0)}
print(json.dumps({**gpus, "cuda": version.value // 1000}))
"""
"""The GPUs' count, the smallest one's memory in MB and the major of the
newest CUDA the driver runs, as exec's `gpu.py measure` prints them, read
through `libcuda.so.1`, which NVIDIA's toolkit mounts into a container."""
HOSTS_BEGIN = "# unicon machine names: begin"
HOSTS_END = "# unicon machine names: end"
APPARMOR_SWITCH = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
APPARMOR_PROFILE = Path("/etc/apparmor.d/unicon-rootlesskit")
TESTED_ON = ("ubuntu", "24.04")
OLDEST_KERNEL = (5, 19)
"""The first with cgroup2's `memory.reclaim`, which exec empties a box's page
cache through."""
REQUIRED_TOOLS = (
    "nft",
    "systemctl",
    "loginctl",
    "runuser",
    "newuidmap",
    "dockerd-rootless-setuptool.sh",
    "dockerd-rootless.sh",
    "docker",
)
NO_LOGIN = ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/usr/bin/false")
FIRST_PERSON_UID = 1000
"""The first uid `useradd` gives a user it is not told is a system user."""
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
# The kernel settings a box's own filter leaves open, with the least each
# may be.
KERNEL = (
    ("kernel.unprivileged_bpf_disabled", 1, "unprivileged BPF refused"),
    ("kernel.perf_event_paranoid", 3, "no perf events for unprivileged users"),
)
USERFAULTFD = "vm.unprivileged_userfaultfd"
# What a probe gets when nothing it sent left the step, so no wall
# refused it: no route, or no such address family.
NO_ROUTE = ("ENETUNREACH", "EADDRNOTAVAIL", "EAFNOSUPPORT")


class MachineError(Exception):
    """A setting or a step that leaves the machine unfit to grade."""


# The labels: the same table as Unicon's (backend/unicon/domain/machines.py), which
# bootstrap's dev runner takes from here too (bootstrap/runners.py).


@dataclass(frozen=True)
class Spec:
    """What the machine leaves for jobs, and its GPUs: the smallest GPU's
    memory in MB and the newest CUDA major the driver runs."""

    memory_mb: int
    cores: int
    disk_gb: int
    gpus: int = 0
    gpu_memory_mb: int = 0
    cuda: int = 0


@dataclass(frozen=True)
class Family:
    name: str
    unit: str
    has: Callable[[Spec], int]
    exact: Callable[[Spec], str]


GPU_MEMORY_SLACK_MB = 64
"""A GPU's memory counts as the next whole GB when it is at most this short
of it: a card reports a little under its size, 4095 MB for a 4 GB card and
24564 MB for a 24 GB one, and would otherwise be labelled a GB smaller."""

FAMILIES = (
    Family(
        "mem",
        "gb",
        lambda spec: spec.memory_mb // 1024,
        lambda spec: f"{spec.memory_mb}mb",
    ),
    Family("cores", "", lambda spec: spec.cores, lambda spec: str(spec.cores)),
    Family("disk", "gb", lambda spec: spec.disk_gb, lambda spec: f"{spec.disk_gb}gb"),
    Family("gpu", "", lambda spec: spec.gpus, lambda spec: str(spec.gpus)),
    Family(
        "gpu-mem",
        "gb",
        lambda spec: (spec.gpu_memory_mb + GPU_MEMORY_SLACK_MB) // 1024,
        lambda spec: f"{spec.gpu_memory_mb}mb",
    ),
    Family("cuda", "", lambda spec: spec.cuda, lambda spec: str(spec.cuda)),
)


def label_names(spec: Spec, owner: str) -> list[str]:
    """Every label: each family's amounts from 1 to what the machine has,
    so each says "at least", the owner, and one label only for showing,
    with the exact figures."""
    found = [
        f"{family.name}-{n}{family.unit}"
        for family in FAMILIES
        for n in range(1, family.has(spec) + 1)
    ]
    shown = "-".join(f"{family.name}{family.exact(spec)}" for family in FAMILIES)
    return [*found, owner, f"spec-{shown}"]


@dataclass(frozen=True)
class Target:
    address: str
    port: int

    @property
    def family(self) -> str:
        return "ip6" if ":" in self.address else "ip"

    def __str__(self) -> str:
        if self.family == "ip6":
            return f"[{self.address}]:{self.port}"
        return f"{self.address}:{self.port}"


OUTSIDE = (
    Target("1.1.1.1", 443),
    Target("8.8.8.8", 443),
    Target("2606:4700:4700::1111", 443),
    Target("2001:4860:4860::8888", 443),
)
"""Where the self-test expects a step not to get, and the machine to: of two
owners, as some networks block one."""


@dataclass(frozen=True)
class Told:
    """What "Add machine" gave, and where the server's name points, looked up
    once at setup and pinned."""

    server: str
    uuid: str
    owner: str
    address: str = ""

    @property
    def host(self) -> str:
        return urlsplit(self.server).hostname or ""

    @property
    def target(self) -> Target:
        parts = urlsplit(self.server)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return Target(self.address, port)

    def check(self) -> None:
        parts = urlsplit(self.server)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise MachineError(f"--server {self.server!r} is not an http(s) URL")
        if f".{self.host}".endswith(".localhost"):
            raise MachineError(
                f"--server {self.server!r} is this machine itself to git, which "
                "fetches a job's files. Use a name that this machine and git can "
                "both reach the site by, such as http://forgejo.192.168.1.5.nip.io:8080"
            )
        try:
            uuid.UUID(self.uuid)
        except ValueError as error:
            raise MachineError(f"--uuid {self.uuid!r} is not a uuid") from error
        if not LABEL.fullmatch(self.owner):
            raise MachineError(f"--owner {self.owner!r} is not a label")


def taken(user: str, home: Path, *, system: bool) -> bool:
    """Whether `user` is a user of the machine that setup did not make. A
    system user taken for the throwaway user would have its traffic walled."""
    import pwd

    try:
        found = pwd.getpwnam(user)
    except KeyError:
        return False
    return (
        found.pw_uid == 0
        or found.pw_shell not in NO_LOGIN
        or Path(found.pw_dir) != home
        or (found.pw_uid < FIRST_PERSON_UID) != system
    )


# What is written. Each is a function of what it is given alone, so a test
# can read it without a machine.


def wall_table(uid: int, allowed: Sequence[Target]) -> str:
    """The wall as an nftables script that replaces any earlier one. The
    containers' traffic and the daemon's own pulls both leave as the
    throwaway user, whose packets are the only ones refused. What the kernel
    sends for itself, such as the packets that find a neighbour over IPv6, is
    no user's, and a rule naming users matches none of it."""
    rules = [
        f"    {t.family} daddr {t.address} tcp dport {t.port} accept" for t in allowed
    ]
    return "\n".join(
        [
            f"table inet {WALL_TABLE}",
            f"delete table inet {WALL_TABLE}",
            f"table inet {WALL_TABLE} {{",
            "  chain output {",
            "    type filter hook output priority filter; policy accept;",
            "    ct state established,related accept",
            *rules,
            f"    meta skuid {uid} reject",
            "  }",
            "}",
            "",
        ]
    )


def pinned_hosts(current: str, names: dict[str, str]) -> str:
    kept: list[str] = []
    inside = False
    for line in current.splitlines():
        if line == HOSTS_BEGIN:
            inside = True
        elif line == HOSTS_END:
            inside = False
        elif not inside:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    lines = [f"{address} {name}" for name, address in sorted(names.items())]
    return "\n".join([*kept, "", HOSTS_BEGIN, *lines, HOSTS_END]) + "\n"


def runtime_folder(uid: int) -> str:
    return f"/run/user/{uid}/unicon-docker"


def daemon_json(uid: int, server: str) -> str:
    runtime = runtime_folder(uid)
    parts = urlsplit(server)
    document: dict[str, object] = {
        "dns": [NOWHERE],
        "log-driver": "json-file",
        "log-opts": LOG_OPTS,
        "exec-root": f"{runtime}/exec",
        "pidfile": f"{runtime}/docker.pid",
        # Group 0 inside is the throwaway user's own group outside, of
        # which the runner's user is a member, so the runner reaches it.
        "group": "root",
        "hosts": [f"unix://{runtime}/docker.sock", f"unix://{DAEMON_SOCKET}"],
        "cdi-spec-dirs": [str(CDI_SPEC.parent)],
    }
    if parts.scheme == "http":
        document["insecure-registries"] = [parts.netloc]
    return json.dumps(document, indent=2) + "\n"


def daemon_unit() -> str:
    """The unit `dockerd-rootless-setuptool.sh` writes, with rootlesskit's
    state in the daemon's runtime folder."""
    tool = shutil.which("dockerd-rootless.sh") or "/usr/bin/dockerd-rootless.sh"
    runtime = "%t/unicon-docker"
    return (
        "[Unit]\n"
        "Description=Unicon rootless Docker\n"
        "Requires=dbus.socket\n\n"
        "[Service]\n"
        f"Environment=PATH={Path(tool).parent}:/sbin:/usr/sbin:/bin\n"
        f"Environment=DOCKERD_ROOTLESS_ROOTLESSKIT_STATE_DIR={runtime}/rootlesskit\n"
        f"ExecStartPre=/usr/bin/mkdir -p -m 0700 {runtime}\n"
        f"ExecStart={tool} --config-file %h/.config/docker/daemon.json\n"
        "ExecReload=/bin/kill -s HUP $MAINPID\n"
        "TimeoutSec=0\n"
        "RestartSec=2\n"
        "Restart=always\n"
        "StartLimitBurst=3\n"
        "StartLimitInterval=60s\n"
        "LimitNOFILE=infinity\n"
        "LimitNPROC=infinity\n"
        "LimitCORE=infinity\n"
        "TasksMax=infinity\n"
        "Delegate=yes\n"
        "Type=notify\n"
        "NotifyAccess=all\n"
        "KillMode=mixed\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def runner_config(told: Told, token: str, spec: Spec, cap: int) -> str:
    """The runner's config, as JSON, which YAML reads as it is. Every job is
    given every GPU."""
    options = f"--add-host={told.host}:{told.address}"
    if spec.gpus:
        options += f" --device {GPU_DEVICE}"
    document = {
        "log": {"level": "info"},
        "runner": {
            "capacity": 1,
            # A step often takes about 2 seconds, the runner's own interval, and
            # one a little longer waits for the ask after the next.
            "fetch_interval": "1s",
            "timeout": f"{RUNNER_TIMEOUT}s",
            "envs": {"UNICON_BOX_USERS": BOX_USERS, "UNICON_CACHE_CAP_BYTES": str(cap)},
        },
        "cache": {"enabled": False},
        "container": {
            "network": "",
            "privileged": True,
            "options": options,
            "valid_volumes": [CACHE_VOLUME],
            "force_pull": False,
            "docker_host": "-",
        },
        "server": {
            "connections": {
                "forgejo": {
                    "url": told.server,
                    "uuid": told.uuid,
                    "token": token,
                    "labels": label_names(spec, told.owner),
                }
            }
        },
    }
    return json.dumps(document, indent=2) + "\n"


def kept_token(config: str, told: Told) -> str | None:
    """The token of the runner `told` names from its config, when setup
    ran for it before, so running again asks for none."""
    connection = json.loads(config)["server"]["connections"]["forgejo"]
    return str(connection["token"]) if connection["uuid"] == told.uuid else None


def measured(memory_mb: int, cores: int, free: int, total: int, cached: int) -> Spec:
    """The disk free has what the cache holds now counted back, and the
    cache's cap taken off, so the cache full still leaves jobs the disk the
    labels say."""
    room = free + cached - SYSTEM_DISK_GB * 2**30 - cache_cap(total)
    return Spec(memory_mb - SYSTEM_MB, cores, max(0, room) // 2**30)


def with_gpus(spec: Spec, measure: str) -> Spec:
    """`spec` with the GPUs exec's measure printed."""
    return replace(spec, **json.loads(measure))


def cache_cap(total: int) -> int:
    return total // CACHE_SHARE


def rootlesskit_profile() -> str:
    """Docker's own profile for an AppArmor that restricts user namespaces:
    `rootlesskit` may make one, and is otherwise unconfined."""
    return (
        "abi <abi/4.0>,\n"
        "include <tunables/global>\n\n"
        f'"{shutil.which("rootlesskit") or "/usr/bin/rootlesskit"}" '
        "flags=(unconfined) {\n"
        "  userns,\n"
        "  include if exists <local/unicon-rootlesskit>\n"
        "}\n"
    )


def wall_unit(uid: int) -> str:
    """The wall at boot, and again after `nftables.service`, whose rules file
    flushes every table, on its restart or reload."""
    return (
        "[Unit]\n"
        "Description=Unicon grading wall\n"
        "DefaultDependencies=no\n"
        "After=nftables.service\n"
        "PartOf=nftables.service\n"
        "ReloadPropagatedFrom=nftables.service\n"
        f"Before=network-pre.target user@{uid}.service\n"
        "Wants=network-pre.target\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "RemainAfterExit=yes\n"
        f"ExecStart=/usr/sbin/nft -f {WALL_FILE}\n"
        f"ExecReload=/usr/sbin/nft -f {WALL_FILE}\n"
        f"ExecStop=-/usr/sbin/nft delete table inet {WALL_TABLE}\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def cgroup_mount(mountinfo: str) -> list[str]:
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) > 5 and fields[4] == str(CGROUP) and " - cgroup2 " in line:
            superblock = line.split(" - ", 1)[1].split()[2]
            return fields[5].split(",") + superblock.split(",")
    raise MachineError(f"{CGROUP} is not a cgroup2 hierarchy")


def cgroup_options(mountinfo: str) -> str:
    """Those the hierarchy has, which a remount would otherwise clear, and
    `memory_localevents`."""
    kept = [o for o in cgroup_mount(mountinfo) if o not in ("rw", "ro", LOCAL_EVENTS)]
    return ",".join(dict.fromkeys([*kept, LOCAL_EVENTS]))


def remounted_with(unit: str) -> list[str]:
    for line in unit.splitlines():
        if line.startswith("ExecStart=") and " -o remount," in line:
            return line.split(" -o remount,", 1)[1].split()[0].split(",")
    raise MachineError(f"{CGROUP_UNIT} remounts nothing")


def cgroup_unit(uid: int, options: str) -> str:
    """`memory_localevents` at boot, so a box killed for its memory does not
    mark exec's container killed."""
    # The hierarchy's own line of mountinfo, its fifth field the mount point,
    # with the option among its superblock's; systemd reads `$$` as `$`.
    took = f"^([^ ]+ ){{4}}{CGROUP} .* - cgroup2 [^ ]+ ([^ ]+,)?{LOCAL_EVENTS}(,|$$)"
    return (
        "[Unit]\n"
        "Description=Unicon: count memory kills in each cgroup alone\n"
        "DefaultDependencies=no\n"
        f"Before=user@{uid}.service\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "RemainAfterExit=yes\n"
        f"ExecStart=/usr/bin/mount -o remount,{options} {CGROUP}\n"
        f"ExecStartPost=/usr/bin/grep -Eq '{took}' /proc/self/mountinfo\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def runner_unit(uid: int) -> str:
    return (
        "[Unit]\n"
        "Description=Unicon grading runner\n"
        f"After=network-online.target unicon-wall.service unicon-cgroup.service "
        f"user@{uid}.service\n"
        "Requires=unicon-wall.service unicon-cgroup.service\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        f"User={RUNNER_USER}\n"
        f"Group={RUNNER_USER}\n"
        f"SupplementaryGroups={GRADER_USER}\n"
        f"Environment=DOCKER_HOST=unix://{DAEMON_SOCKET}\n"
        f"Environment=HOME={RUNNER_STATE}\n"
        f"WorkingDirectory={RUNNER_STATE}\n"
        f"ExecStartPre=+/usr/sbin/nft list table inet {WALL_TABLE}\n"
        f"ExecStart={RUNNER_BINARY} daemon --config {RUNNER_CONFIG}\n"
        "Restart=always\n"
        "RestartSec=5\n"
        "NoNewPrivileges=yes\n"
        "ProtectSystem=strict\n"
        "ProtectHome=yes\n"
        "PrivateTmp=yes\n"
        f"ReadWritePaths={RUNNER_STATE}\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def prune_units() -> tuple[str, str]:
    """A daily removal of every image but the self-test's and the two
    newest; one in use is not removed."""
    # systemd reads `$$` as `$`.
    kept = f"$$(docker image inspect --format {{{{.Id}}}} {SELF_TEST_IMAGE})"
    old = (
        "docker image ls --quiet --no-trunc | uniq"
        f' | grep -vxF "{kept}" | tail -n +3 | xargs -r docker image rm'
    )
    service = (
        "[Unit]\n"
        "Description=Unicon: remove old exec images\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"Environment=DOCKER_HOST=unix://{DAEMON_SOCKET}\n"
        f"ExecStart=-/bin/sh -c '{old}'\n"
    )
    timer = (
        "[Unit]\n"
        "Description=Unicon: remove old exec images daily\n\n"
        "[Timer]\n"
        "OnCalendar=daily\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    return service, timer


def slice_memory(memory_mb: int) -> int:
    return (memory_mb - SYSTEM_MB) * 2**20


def slice_drop_in(memory_mb: int) -> str:
    return f"[Slice]\nMemoryMax={slice_memory(memory_mb)}\nMemorySwapMax=0\n"


def system_warning(os_release: str) -> str | None:
    values = dict(line.split("=", 1) for line in os_release.splitlines() if "=" in line)
    found = tuple(values.get(key, "").strip('"') for key in ("ID", "VERSION_ID"))
    if found == TESTED_ON:
        return None
    return (
        f"this is {' '.join(found).strip() or 'an unknown system'}, not Ubuntu "
        "24.04, the one this setup was run on: allowed when the self-test passes"
    )


def kernel_version(release: str) -> tuple[int, ...]:
    """The first two numbers of a release such as `6.8.0-49-generic`."""
    return tuple(int(number) for number in re.findall(r"\d+", release)[:2])


def read_cpu_list(text: str) -> list[int]:
    """CPUs as the kernel lists them, `0-3,6`, one by one."""
    cpus: list[int] = []
    for part in text.strip().split(","):
        first, _, last = part.partition("-")
        cpus += range(int(first), int(last or first) + 1)
    return sorted(cpus)


# Running things.


def run(
    *command: str,
    check: bool = True,
    capture: bool = False,
    stdin: str | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        done = subprocess.run(
            command,
            check=False,
            text=True,
            input=stdin,
            capture_output=capture,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise MachineError(f"{command[0]} took over {timeout} s") from error
    if check and done.returncode != 0:
        detail = (done.stderr or "").strip() if capture else ""
        raise MachineError(
            f"{' '.join(command[:3])} exited {done.returncode}"
            + (f": {detail}" if detail else "")
        )
    return done


def as_user(uid: int, *command: str, **options: object) -> str:
    environment = (
        f"XDG_RUNTIME_DIR=/run/user/{uid}",
        f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus",
        "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    )
    return run(
        "runuser",
        "-u",
        GRADER_USER,
        "--",
        "env",
        *environment,
        *command,
        capture=True,
        **options,  # type: ignore[arg-type]
    ).stdout


def docker_done(
    *arguments: str, check: bool = True, timeout: float = 300
) -> subprocess.CompletedProcess[str]:
    return run(
        "docker",
        "-H",
        f"unix://{DAEMON_SOCKET}",
        *arguments,
        check=check,
        capture=True,
        timeout=timeout,
    )


def docker(*arguments: str, check: bool = True, timeout: float = 300) -> str:
    return docker_done(*arguments, check=check, timeout=timeout).stdout


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    with os.fdopen(descriptor, "w") as file:
        os.fchmod(file.fileno(), mode)
        file.write(text)
    temporary.replace(path)


def say(message: str) -> None:
    print(message, flush=True)


# Setup.


def setup(told: Told) -> int:
    """Set the machine up closed: the runner stopped first, the wall down
    only while the daemon has nothing running, and the runner enabled last,
    once the self-test passes."""
    told.check()
    gpu = check_machine()
    # Looked up without our pin, so a moved Forgejo is found, and the pin put
    # back: until the new one is written, the runner of an earlier setup needs
    # it.
    hosts = HOSTS.read_text()
    HOSTS.write_text(pinned_hosts(hosts, {}))
    try:
        told = replace(told, address=address_of(told.host))
    finally:
        HOSTS.write_text(hosts)
    token = token_for(told)
    with contextlib.suppress(OSError):
        warning = system_warning(Path("/etc/os-release").read_text())
        if warning:
            say(f"warning: {warning}")

    # Nothing is graded until the self-test passes again.
    run("systemctl", "disable", "--now", RUNNER_UNIT, check=False, capture=True)
    grader = make_users()
    uid = grader.pw_uid
    take_wall_down(uid)
    disable_root_docker()
    allow_rootlesskit()
    count_kills_locally(uid)
    make_daemon(grader, told, gpu=gpu)
    pull(SELF_TEST_IMAGE)
    clear_leftovers()
    install_runner()
    if docker_done("volume", "inspect", CACHE_VOLUME, check=False).returncode:
        docker("volume", "create", CACHE_VOLUME)
    put_wall_up(uid, told.target)

    spec, cap = measure_machine(gpu=gpu)
    write_runner(runner_config(told, token, spec, cap))
    write(TOLD, json.dumps(asdict(told), indent=2) + "\n")
    write_units(uid)

    if self_test() != 0:
        say("the self-test failed, so the runner is not enabled")
        return 1
    run(
        "systemctl", "enable", "--now", RUNNER_UNIT, f"{PRUNE_UNIT}.timer", capture=True
    )
    run("systemctl", "start", f"{PRUNE_UNIT}.service", capture=True)
    gpus = f", GPUs: {spec.gpus}, {spec.gpu_memory_mb} MB each, CUDA {spec.cuda}"
    say(
        f"runner started: {spec.memory_mb} MB, {spec.cores} cores, "
        f"{spec.disk_gb} GB of disk{gpus if spec.gpus else ''}, owner {told.owner}"
    )
    return 0


def check_machine() -> bool:
    """Refuse a machine setup cannot use, before anything on it changes, and
    say whether it has a GPU."""
    if os.geteuid() != 0:
        raise MachineError("run as root")
    release = os.uname().release
    if kernel_version(release) < OLDEST_KERNEL:
        raise MachineError(
            f"the kernel is {release}, and grading needs Linux 5.19 or newer: "
            "update it, then run this again"
        )
    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
    if missing:
        raise MachineError(
            f"not installed: {', '.join(missing)}. Install docker-ce, "
            "docker-ce-rootless-extras, uidmap, nftables and systemd"
        )
    gpu = NVIDIA_DRIVER.exists()
    if (
        gpu
        and run("systemctl", "cat", CDI_REFRESH, check=False, capture=True).returncode
    ):
        raise MachineError(
            "NVIDIA's driver is loaded but not its container toolkit: "
            "install nvidia-container-toolkit 1.18 or newer"
        )
    for user, home, system in (
        (GRADER_USER, Path("/home") / GRADER_USER, False),
        (RUNNER_USER, RUNNER_STATE, True),
    ):
        if taken(user, home, system=system):
            raise MachineError(f"the user {user} is one this setup did not make")
    return gpu


def address_of(host: str) -> str:
    """IPv4 first, pinned so neither the runner nor a job asks again."""
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as error:
        raise MachineError(f"cannot look up {host}: {error}") from error
    addresses = [str(entry[4][0]) for entry in found]
    return sorted(addresses, key=lambda address: ":" in address)[0]


def token_for(told: Told) -> str:
    """Never taken as an argument, so it is in neither the shell's history
    nor `ps`."""
    with contextlib.suppress(OSError):
        kept = kept_token(RUNNER_CONFIG.read_text(), told)
        if kept is not None:
            return kept
    token = getpass.getpass("The machine's token, as Unicon showed it: ").strip()
    if not token:
        raise MachineError("no token given")
    return token


def make_users() -> pwd.struct_passwd:
    """The throwaway user lingers so its daemon runs without a login. The
    runner's user is in its group so it reaches the daemon's socket."""
    import pwd

    for user, options in (
        (GRADER_USER, ("--create-home", "--home-dir", f"/home/{GRADER_USER}")),
        (RUNNER_USER, ("--system", "--home-dir", str(RUNNER_STATE))),
    ):
        try:
            pwd.getpwnam(user)
        except KeyError:
            say(f"making the user {user}")
            run("useradd", *options, "--shell", "/usr/sbin/nologin", user)
    run("usermod", "--append", "--groups", GRADER_USER, RUNNER_USER)
    grader = pwd.getpwnam(GRADER_USER)
    for table in ("/etc/subuid", "/etc/subgid"):
        if subordinate_count(Path(table), GRADER_USER) < 65536:
            raise MachineError(f"{table} gives {GRADER_USER} fewer than 65,536 ids")
    write(
        UNITS / "user@.service.d/delegate.conf",
        "[Service]\nDelegate=" + " ".join(DELEGATED) + "\n",
    )
    run("systemctl", "daemon-reload")
    run("loginctl", "enable-linger", GRADER_USER)
    runtime = Path(f"/run/user/{grader.pw_uid}")
    for _ in range(30):
        if (runtime / "bus").exists():
            break
        time.sleep(1)
    else:
        raise MachineError(f"{GRADER_USER}'s systemd did not start")
    return grader


def subordinate_count(table: Path, user: str) -> int:
    total = 0
    for line in table.read_text().splitlines():
        name, _, rest = line.partition(":")
        if name == user:
            total += int(rest.split(":")[1])
    return total


def stop_daemon(uid: int) -> None:
    """Before the wall comes down: a job's container outlives its runner."""
    if not DAEMON_SOCKET.exists():
        return
    running = docker("ps", "--quiet", check=False, timeout=60).split()
    if running:
        docker("kill", *running, check=False, timeout=60)
    as_user(uid, "systemctl", "--user", "stop", DAEMON_UNIT, check=False, timeout=120)
    # With no daemon to answer, the CLI still prints an empty line.
    if docker(
        "info", "--format", "{{.ServerVersion}}", check=False, timeout=60
    ).strip():
        raise MachineError("the daemon did not stop, so the wall stays up")


def take_wall_down(uid: int) -> None:
    """Through its own unit, written first so that it knows how."""
    write(UNITS / "unicon-wall.service", wall_unit(uid))
    run("systemctl", "daemon-reload")
    stop_daemon(uid)
    run("systemctl", "stop", "unicon-wall.service", check=False, capture=True)


def put_wall_up(uid: int, allowed: Target) -> None:
    write(WALL_FILE, wall_table(uid, [allowed]))
    run("systemctl", "enable", "unicon-wall.service", capture=True)
    run("systemctl", "restart", "unicon-wall.service", capture=True)


def disable_root_docker() -> None:
    """No step uses the root daemon, and its group is root on the machine."""
    found = run(
        "systemctl", "disable", "--now", *ROOT_DOCKER, check=False, capture=True
    )
    if found.returncode == 0:
        say("root Docker: stopped and disabled")


def allow_rootlesskit() -> None:
    if not APPARMOR_SWITCH.exists() or APPARMOR_SWITCH.read_text().strip() != "1":
        return
    write(APPARMOR_PROFILE, rootlesskit_profile())
    run("apparmor_parser", "--replace", str(APPARMOR_PROFILE))
    say("AppArmor: rootlesskit may make its user namespace")


def count_kills_locally(uid: int) -> None:
    write(CGROUP_UNIT, cgroup_unit(uid, cgroup_options(MOUNTINFO.read_text())))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "unicon-cgroup.service", capture=True)
    started = run(
        "systemctl", "restart", "unicon-cgroup.service", check=False, capture=True
    )
    if started.returncode != 0:
        say(f"warning: {CGROUP} did not take {LOCAL_EVENTS}; the self-test says why")


def make_daemon(grader: pwd.struct_passwd, told: Told, *, gpu: bool) -> None:
    # In place, not renamed over: in a container /etc/hosts is a mount.
    HOSTS.write_text(pinned_hosts(HOSTS.read_text(), {told.host: told.address}))
    write(
        SOCKET_TMPFILES,
        f"d {SOCKET_DIRECTORY} 0750 {GRADER_USER} {GRADER_USER} -\n",
    )
    run("systemd-tmpfiles", "--create", str(SOCKET_TMPFILES))
    if gpu:
        write_cdi_spec()
    write_daemon(grader, told.server)
    start_daemon(grader.pw_uid)


def write_daemon(grader: pwd.struct_passwd, server: str) -> None:
    """As the throwaway user, whose folder it is: root writing there would
    follow whatever links it left."""
    home = Path(grader.pw_dir)
    for folder, name, text in (
        (home / ".config/docker", "daemon.json", daemon_json(grader.pw_uid, server)),
        (home / ".config/systemd/user", DAEMON_UNIT, daemon_unit()),
    ):
        as_user(
            grader.pw_uid,
            "sh",
            "-c",
            'umask 077 && mkdir -p "$1" && cat > "$1/$2.new" '
            '&& mv -f "$1/$2.new" "$1/$2"',
            "sh",
            str(folder),
            name,
            stdin=text,
        )
    as_user(grader.pw_uid, "systemctl", "--user", "daemon-reload")


def write_cdi_spec() -> None:
    """NVIDIA's CDI spec written to `CDI_SPEC` by the toolkit's own refresh
    service, now and on every later boot or driver change."""
    write(CDI_REFRESH_ENV, f"NVIDIA_CTK_CDI_OUTPUT_FILE_PATH={CDI_SPEC}\n")
    CDI_SPEC.unlink(missing_ok=True)
    run("systemctl", "restart", CDI_REFRESH, capture=True)
    if not CDI_SPEC.is_file():
        raise MachineError(f"{CDI_REFRESH} wrote no {CDI_SPEC}")
    say(f"NVIDIA's CDI spec: {CDI_SPEC}")


def measure_gpus() -> str:
    """The GPUs, measured in the self-test's image, exec's own base, given
    them as a job is: setup holds no exec, which each job pulls itself."""
    return docker(
        "run",
        "--rm",
        "--device",
        GPU_DEVICE,
        "--entrypoint",
        "python3",
        SELF_TEST_IMAGE,
        "-I",
        "-c",
        GPU_MEASURE,
        timeout=120,
    )


def start_daemon(uid: int) -> None:
    """Restarted, since rootlesskit copies /etc as it starts, so the pinned
    name reaches it only so."""
    as_user(uid, "dockerd-rootless-setuptool.sh", "check", timeout=300)
    as_user(uid, "systemctl", "--user", "enable", DAEMON_UNIT)
    as_user(uid, "systemctl", "--user", "reset-failed", DAEMON_UNIT)
    as_user(uid, "systemctl", "--user", "restart", DAEMON_UNIT, timeout=300)
    for _ in range(60):
        if docker("info", "--format", "{{.ServerVersion}}", check=False).strip():
            return
        time.sleep(1)
    raise MachineError(f"the daemon did not answer on {DAEMON_SOCKET}")


def pull(image: str, tries: int = 3) -> None:
    """A pull, tried again a few seconds later, since a registry that drops
    one request should not stop a setup."""
    say(f"pulling {image}")
    for attempt in range(tries):
        try:
            docker("pull", "-q", image, timeout=900)
            return
        except MachineError:
            if attempt == tries - 1:
                raise
            time.sleep(5)


def clear_leftovers() -> None:
    """What a job cut off before the runner's own cleanup left."""
    docker("container", "prune", "--force")
    volumes = [
        found
        for found in docker("volume", "ls", "--quiet").split()
        if found != CACHE_VOLUME
    ]
    if volumes:
        docker("volume", "rm", "--force", *volumes)


def install_runner() -> None:
    """Copied out of its pinned image, so the runner runs on the machine as
    its own user, outside the wall."""
    pull(RUNNER_IMAGE)
    container = docker("create", RUNNER_IMAGE).strip()
    staging = Path(
        tempfile.mkdtemp(prefix=".forgejo-runner-", dir=RUNNER_BINARY.parent)
    )
    try:
        copied = staging / RUNNER_BINARY.name
        docker("cp", f"{container}:{RUNNER_IN_IMAGE}", str(copied))
        if copied.is_symlink() or not copied.is_file():
            raise MachineError(f"the runner image's {RUNNER_IN_IMAGE} is not a file")
        os.chown(copied, 0, 0)
        copied.chmod(0o755)
        copied.replace(RUNNER_BINARY)
    finally:
        docker("rm", container, check=False)
        docker("image", "rm", RUNNER_IMAGE, check=False)
        shutil.rmtree(staging, ignore_errors=True)


def measure_machine(*, gpu: bool) -> tuple[Spec, int]:
    """What the machine leaves for jobs, and the package cache's cap."""
    root = Path(docker("info", "--format", "{{.DockerRootDir}}").strip())
    disk = shutil.disk_usage(root)
    cache = Path(
        docker("volume", "inspect", "--format", "{{.Mountpoint}}", CACHE_VOLUME).strip()
    )
    spec = measured(
        memory_total() // 2**20,
        len(read_cpu_list(ONLINE_CPUS.read_text())),
        disk.free,
        disk.total,
        used(cache),
    )
    if gpu:
        spec = with_gpus(spec, measure_gpus())
    return spec, cache_cap(disk.total)


def write_runner(config: str) -> None:
    """Its config holds the runner's token, so only its own user reads it."""
    import pwd

    runner = pwd.getpwnam(RUNNER_USER)
    RUNNER_STATE.mkdir(mode=0o700, exist_ok=True)
    os.chown(RUNNER_STATE, runner.pw_uid, runner.pw_gid)
    write(RUNNER_CONFIG, config, 0o600)
    os.chown(RUNNER_CONFIG, runner.pw_uid, runner.pw_gid, follow_symlinks=False)


def write_units(uid: int) -> None:
    write(UNITS / RUNNER_UNIT, runner_unit(uid))
    service, timer = prune_units()
    write(UNITS / f"{PRUNE_UNIT}.service", service)
    write(UNITS / f"{PRUNE_UNIT}.timer", timer)
    write(
        UNITS / f"user-{uid}.slice.d" / "unicon-memory.conf",
        slice_drop_in(memory_total() // 2**20),
    )
    run("systemctl", "daemon-reload")


def used(folder: Path) -> int:
    """The bytes the files under `folder` hold on the disk."""
    return sum(
        (Path(top) / name).lstat().st_blocks * 512
        for top, _, names in os.walk(folder)
        for name in names
    )


def memory_total() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    raise MachineError("cannot read the machine's memory")


# The self-test.

PROBE = """
import errno, json, socket, sys
def said(error):
    return errno.errorcode.get(error.errno, type(error).__name__)
out = {}
for address, port in json.loads(sys.argv[1]):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    try:
        s = socket.socket(family, socket.SOCK_STREAM)
    except OSError as error:
        out[f"{address}:{port}"] = said(error)
        continue
    s.settimeout(4)
    try:
        s.connect((address, port))
        out[f"{address}:{port}"] = "connected"
    except OSError as error:
        out[f"{address}:{port}"] = said(error)
    finally:
        s.close()
try:
    socket.getaddrinfo("example.com", 443)
    out["lookup"] = "answered"
except OSError as error:
    out["lookup"] = type(error).__name__
print(json.dumps(out))
"""

MEMORY_HOG = "x = bytearray(256 * 2**20); print('kept', len(x))"
FORK_BOMB = """
import os, time
made = 0
try:
    for _ in range(200):
        if os.fork() == 0:
            time.sleep(5); os._exit(0)
        made += 1
except OSError:
    pass
print(made)
"""
# What a box is to the job container exec runs in: a child cgroup with a
# memory limit of its own, whose process is killed for going over it.
BOX_KILLED = """
import os, subprocess
root = "/sys/fs/cgroup"
os.makedirs(root + "/init", exist_ok=True)
with open(root + "/init/cgroup.procs", "w") as f:
    f.write(str(os.getpid()))
with open(root + "/cgroup.subtree_control", "w") as f:
    f.write("+memory")
os.makedirs(root + "/box", exist_ok=True)
with open(root + "/box/memory.max", "w") as f:
    f.write(str(32 * 2**20))
try:
    with open(root + "/box/memory.swap.max", "w") as f:
        f.write("0")
except OSError:
    pass
def enter():
    with open(root + "/box/cgroup.procs", "w") as f:
        f.write("0")
subprocess.call(["python3", "-c", "x = bytearray(256 * 2**20)"], preexec_fn=enter)
events = dict(line.split() for line in open(root + "/box/memory.events"))
print(events.get("oom_kill", "0"))
"""
BLOCK_DEVICES = """
import os, stat
opened = []
for name in sorted(os.listdir("/dev")):
    path = "/dev/" + name
    try:
        if not stat.S_ISBLK(os.lstat(path).st_mode):
            continue
        os.close(os.open(path, os.O_RDONLY))
        opened.append(name)
    except OSError:
        pass
print(" ".join(opened))
"""


@dataclass
class Report:
    failed: list[str] = field(default_factory=list)

    def check(self, passed: bool, what: str, detail: str = "") -> bool:
        say(f"{'ok  ' if passed else 'FAIL'} {what}{f' ({detail})' if detail else ''}")
        if not passed:
            self.failed.append(what)
        return passed

    def untested(self, what: str, why: str) -> None:
        say(f"--   {what} (not tested: {why})")


def self_test() -> int:
    import pwd

    if os.geteuid() != 0:
        raise MachineError("run as root")
    told = Told(**json.loads(TOLD.read_text()))
    report = Report()
    grader = pwd.getpwnam(GRADER_USER)
    say("self-test")
    wall_up = (
        run(
            "nft", "list", "table", "inet", WALL_TABLE, check=False, capture=True
        ).returncode
        == 0
    )
    report.check(wall_up, f"the nftables table {WALL_TABLE} is loaded")
    if not check_daemon(grader, report):
        say(f"{len(report.failed)} checks failed, and the rest need the daemon")
        return 1
    check_root_docker(report)
    held = check_reach(told.target, grader, report)
    check_limits(report)
    check_slice(grader, report)
    check_kills(report)
    check_block_devices(report)
    check_kernel(report)
    check_gpus(report)
    say(f"network wall: {'on' if wall_up and held else 'off'}")
    if report.failed:
        say(f"{len(report.failed)} checks failed")
        return 1
    return 0


def check_daemon(grader: pwd.struct_passwd, report: Report) -> bool:
    """False when the daemon does not answer."""
    done = docker_done("info", "--format", "{{json .}}", check=False)
    if not report.check(
        done.returncode == 0,
        f"the daemon answers on {DAEMON_SOCKET}",
        f"exit {done.returncode}" if done.returncode else "",
    ):
        return False
    info = json.loads(done.stdout)
    options = " ".join(info.get("SecurityOptions") or [])
    report.check("name=rootless" in options, "the daemon is rootless", options)
    report.check(
        info.get("CgroupVersion") == "2" and info.get("CgroupDriver") == "systemd",
        "the daemon runs on cgroup v2 under systemd",
        f"{info.get('CgroupDriver')} v{info.get('CgroupVersion')}",
    )
    uid = grader.pw_uid
    controllers = Path(
        f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/"
        "cgroup.controllers"
    )
    have = set(controllers.read_text().split()) if controllers.exists() else set()
    report.check(
        set(DELEGATED) <= have,
        "cpu, cpuset, io, memory and pids are delegated",
        " ".join(sorted(have)),
    )
    return True


def check_root_docker(report: Report) -> None:
    states = run(
        "systemctl", "is-active", *ROOT_DOCKER, check=False, capture=True
    ).stdout.split()
    active = [
        unit
        for unit, state in zip(ROOT_DOCKER, states, strict=False)
        if state == "active"
    ]
    report.check(
        not active,
        "the root Docker is stopped",
        f"{' and '.join(active)} active" if active else "",
    )


def machine_addresses() -> list[str]:
    found = json.loads(run("ip", "-j", "address", capture=True).stdout)
    return [
        entry["local"]
        for link in found
        for entry in link.get("addr_info", [])
        if entry.get("scope") == "global"
    ]


@contextlib.contextmanager
def listening() -> Iterator[int]:
    """A listener on every address of the machine, IPv4 and IPv6, on a free
    port, so a refused connection is the wall's and not an empty port's."""
    server = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    server.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("::", 0))
    server.listen(64)
    server.settimeout(0.5)
    stop = threading.Event()

    def accept() -> None:
        while not stop.is_set():
            with contextlib.suppress(OSError):
                server.accept()[0].close()

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    try:
        yield server.getsockname()[1]
    finally:
        stop.set()
        thread.join()
        server.close()


def probe(targets: Sequence[Target], *before: str) -> dict[str, str]:
    found = json.dumps([[t.address, t.port] for t in targets])
    output = run(*before, "python3", "-c", PROBE, found, capture=True, timeout=120)
    return dict(json.loads(output.stdout.strip().splitlines()[-1]))


def held_at(report: Report, what: str, control: str, seen: str, side: str) -> bool:
    """False only when `seen` got through. "Not tested" when root does not get
    there either (`control`), or `side` has no route, since then no wall
    refused it."""
    if control not in ("connected", "answered"):
        report.untested(what, f"the machine itself does not get there: {control}")
        return True
    if seen in NO_ROUTE:
        report.untested(what, f"{side} has no route there: {seen}")
        return True
    return report.check(seen not in ("connected", "answered"), what, seen)


def check_reach(allowed: Target, grader: pwd.struct_passwd, report: Report) -> bool:
    """From a container on a network made as the runner makes one per job,
    then as the throwaway user in the machine's own network namespace,
    where the daemon's pulls leave."""
    outside = list(OUTSIDE)
    network = "unicon-self-test"
    docker("network", "rm", network, check=False)
    docker("network", "create", "--ipv6", network, check=False)
    if network not in docker("network", "ls", "--format", "{{.Name}}"):
        docker("network", "create", network)
    try:
        with listening() as port:
            own = [Target(address, port) for address in machine_addresses()]
            own.append(Target("10.0.2.2", port))
            loopback = [Target("127.0.0.53", 53), Target("127.0.0.1", port)]
            control = probe([*outside, *loopback])
            # The listener answers on every address, so root needs no try.
            control |= {f"{t.address}:{t.port}": "connected" for t in own}
            targets = [allowed, *outside, *own]
            raw = docker(
                "run",
                "--rm",
                "--network",
                network,
                "--entrypoint",
                "python3",
                SELF_TEST_IMAGE,
                "-c",
                PROBE,
                json.dumps([[t.address, t.port] for t in targets]),
                timeout=120,
            )
            step = dict(json.loads(raw.strip().splitlines()[-1]))
            user = probe(
                [*outside, *loopback],
                "runuser",
                "-u",
                GRADER_USER,
                "--",
                "env",
                f"XDG_RUNTIME_DIR=/run/user/{grader.pw_uid}",
                "PATH=/usr/local/bin:/usr/bin:/bin",
            )
    finally:
        docker("network", "rm", network, check=False)

    def key(target: Target) -> str:
        return f"{target.address}:{target.port}"

    report.check(
        step[key(allowed)] == "connected",
        f"a step reaches the server at {allowed}",
        step[key(allowed)],
    )
    held = True
    for target in outside:
        what = f"a step does not reach {target} outside"
        held &= held_at(report, what, control[key(target)], step[key(target)], "a step")
    tested = [
        target
        for target in outside
        if control[key(target)] == "connected" and step[key(target)] not in NO_ROUTE
    ]
    report.check(bool(tested), "at least one outside address was tested from a step")
    for target in own:
        what = f"a step does not reach the machine at {target}"
        held &= held_at(report, what, control[key(target)], step[key(target)], "a step")
    held &= held_at(
        report, "a step's lookup gets no answer", control["lookup"], step["lookup"], ""
    )
    for target in [*outside, *loopback]:
        what = f"the throwaway user does not reach {target}"
        side = "the throwaway user"
        held &= held_at(report, what, control[key(target)], user[key(target)], side)
    held &= held_at(
        report,
        "the throwaway user's lookup gets no answer",
        control["lookup"],
        user["lookup"],
        "the throwaway user",
    )
    return held


def check_slice(grader: pwd.struct_passwd, report: Report) -> None:
    held = CGROUP / "user.slice" / f"user-{grader.pw_uid}.slice" / "memory.max"
    wanted = str(slice_memory(memory_total() // 2**20))
    found = held.read_text().strip() if held.exists() else "nothing"
    report.check(
        found == wanted,
        f"the throwaway user's slice is capped at {wanted} bytes",
        found,
    )


def check_limits(report: Report) -> None:
    limited = ("--memory", "64m", "--memory-swap", "64m", "--pids-limit", "32")
    python = ("--entrypoint", "python3", SELF_TEST_IMAGE, "-c")
    hog = docker_done(
        "run", "--rm", *limited, *python, MEMORY_HOG, check=False, timeout=120
    )
    report.check(
        hog.returncode == 137,
        "a container over its memory limit is killed",
        f"exit {hog.returncode}",
    )
    forks = docker(
        "run", "--rm", *limited, *python, FORK_BOMB, check=False, timeout=120
    ).strip()
    report.check(
        forks.isdigit() and int(forks) < 32,
        "a container stops at its process limit",
        f"{forks or 'nothing'} processes made of 200",
    )


def run_marked(
    name: str, *arguments: str
) -> tuple[subprocess.CompletedProcess[str], str]:
    """How a container ended, and whether Docker marked it killed for memory."""
    docker("rm", "-f", name, check=False)
    try:
        ran = docker_done("run", "--name", name, *arguments, check=False, timeout=120)
        marked = docker("inspect", "--format", "{{.State.OOMKilled}}", name).strip()
    finally:
        docker("rm", "-f", name, check=False)
    return ran, marked


def check_kills(report: Report) -> None:
    """A container's own out-of-memory kill marks it killed; its child
    cgroup's, as a box's is, does not, when the hierarchy counts each
    cgroup's kills alone."""
    mounted = cgroup_mount(MOUNTINFO.read_text())
    report.check(
        LOCAL_EVENTS in mounted,
        f"{CGROUP} counts each cgroup's memory kills alone ({LOCAL_EVENTS})",
        ",".join(mounted),
    )
    remount = remounted_with(CGROUP_UNIT.read_text()) if CGROUP_UNIT.is_file() else []
    lost = [option for option in remount if option not in mounted]
    report.check(
        bool(remount) and not lost,
        f"{CGROUP} kept every option it was remounted with",
        f"lost {','.join(lost)}" if lost else "" if remount else f"no {CGROUP_UNIT}",
    )
    python = ("--entrypoint", "python3", SELF_TEST_IMAGE, "-c")
    # Docker now and then misses a container's own kill, and never marks that
    # container, so up to four more are tried.
    for name, again, arguments, wanted, what in (
        (
            "unicon-self-test-own",
            4,
            ("--memory", "64m", "--memory-swap", "64m", *python, MEMORY_HOG),
            "true",
            "a container over its own memory is marked killed",
        ),
        (
            "unicon-self-test-box",
            0,
            ("--privileged", *python, BOX_KILLED),
            "false",
            "a container whose box was killed for its memory is not marked killed",
        ),
    ):
        ran, marked = run_marked(name, *arguments)
        for _ in range(again):
            if marked == wanted:
                break
            ran, marked = run_marked(name, *arguments)
        detail = f"exit {ran.returncode}, OOMKilled {marked}"
        if name.endswith("box"):
            killed = ran.stdout.strip().splitlines()[-1:] == ["1"]
            report.check(
                marked == wanted and ran.returncode == 0 and killed,
                what,
                detail + ("" if killed else ", the box was not killed"),
            )
        else:
            report.check(marked == wanted, what, detail)


def check_block_devices(report: Report) -> None:
    opened = docker(
        "run",
        "--rm",
        "--privileged",
        "--entrypoint",
        "python3",
        SELF_TEST_IMAGE,
        "-c",
        BLOCK_DEVICES,
        timeout=120,
    ).strip()
    report.check(
        not opened,
        "a privileged container opens no block device",
        f"opened {opened}" if opened else "",
    )


def check_kernel(report: Report) -> None:
    for name, least, what in KERNEL:
        value = read_sysctl(name)
        report.check(
            value is not None and value >= least,
            f"{name} at least {least}: {what}",
            f"is {value}",
        )
    value = read_sysctl(USERFAULTFD)
    report.check(
        value in (None, 0),
        f"{USERFAULTFD} 0 or absent: userfaultfd for user-mode faults only",
        "absent" if value is None else f"is {value}",
    )


def check_gpus(report: Report) -> None:
    """A job's container sees a GPU, when NVIDIA's driver is loaded."""
    if not NVIDIA_DRIVER.exists():
        report.untested("a job sees the machine's GPUs", "no NVIDIA driver")
        return
    try:
        found = json.loads(measure_gpus())
    except MachineError as error:
        report.check(False, "a job sees the machine's GPUs", str(error))
        return
    report.check(
        found["gpus"] > 0,
        "a job sees the machine's GPUs",
        f"GPUs: {found['gpus']}, {found['gpu_memory_mb']} MB each, "
        f"CUDA {found['cuda']}",
    )


def read_sysctl(name: str) -> int | None:
    path = Path("/proc/sys") / name.replace(".", "/")
    try:
        return int(path.read_text().split()[0])
    except (OSError, ValueError):
        return None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="setup.py")
    commands = parser.add_subparsers(dest="command", required=True)
    told = commands.add_parser("setup", help="set this machine up as a grading machine")
    told.add_argument("--server", required=True, help="Forgejo's URL")
    told.add_argument("--uuid", required=True, help="the runner's uuid")
    told.add_argument("--owner", required=True, help="the runner's owner label")
    commands.add_parser("self-test", help="check this machine is fit to grade")
    options = parser.parse_args(argv)
    try:
        if options.command == "setup":
            return setup(Told(options.server, options.uuid, options.owner))
        return self_test()
    except MachineError as error:
        print(f"setup.py: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

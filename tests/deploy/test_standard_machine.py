"""A Standard machine's start script: which machine a container is, and what it
tells Forgejo it has. `tests/e2e/standard.py` runs the whole machine."""

from __future__ import annotations

import fcntl
import importlib.util
import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from bootstrap import runners

MACHINE = Path(__file__).resolve().parents[2] / "deploy" / "machine"
CONTAINER_FLAGS = (
    "--name unicon-grader --restart unless-stopped -v unicon-cache:/cache "
    "--security-opt seccomp=unconfined --security-opt apparmor=rootlesskit "
    "--security-opt systempaths=unconfined"
)
"""As in Unicon (backend/unicon/domain/machines.py)."""
HELD = "sha256:" + "a" * 64
LINE = ["--server", "http://forgejo.test", "--uuid", "one", "--owner", "org-acme"]


SPEC = runners.Spec(memory_mb=2048, cores=1, disk_gb=1)
SHOWN = "spec-mem2048mb-cores1-disk1gb-gpu0-gpu-mem0mb-cuda0"


@pytest.fixture
def script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The script, its folders under `tmp_path`, on a computer whose sandbox
    starts."""
    monkeypatch.setitem(sys.modules, "setup", runners.SETUP)
    spec = importlib.util.spec_from_file_location(
        "standard_start", MACHINE / "standard" / "start.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "standard_start", module)
    spec.loader.exec_module(module)
    monkeypatch.setenv("UNICON_EXEC_DIGEST", HELD)
    (tmp_path / "uid_map").write_text("         0 2000000000      65536\n")
    for name, path in {
        "UID_MAP": "uid_map",
        "KEPT": "machine.json",
        "IN_USE": "machine.lock",
        "HOME": "home",
        "WORK": "home/work",
        "CONFIG": "home/config.json",
        "STARTED": "home/started",
    }.items():
        monkeypatch.setattr(module, name, tmp_path / path)
    monkeypatch.setattr(module.setup, "kernel_version", lambda _: (6, 8))
    monkeypatch.setattr(module.subprocess, "run", lambda *_, **__: sandbox(0))
    return module


@pytest.fixture
def start(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The script where Forgejo knows one token, `right`."""
    monkeypatch.setattr(script, "measured", lambda _: (SPEC, 7))
    monkeypatch.setattr(script, "knows", lambda machine: machine.token == "right")
    monkeypatch.setattr(script, "serve", lambda machine, *_: f"serves {machine.uuid}")
    return script


class Site(BaseHTTPRequestHandler):
    """A Forgejo that knows the token `right`, and whose answer about the exec
    that grades is cut short."""

    def do_POST(self) -> None:
        known = self.headers["x-runner-token"] == "right"
        self.send_response(200 if known else 401)
        self.end_headers()

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "100")
        self.end_headers()
        self.wfile.write(b"short")

    def log_message(self, *_: object) -> None: ...


@pytest.fixture
def site() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def answers(
    monkeypatch: pytest.MonkeyPatch, start: ModuleType, *tokens: str
) -> list[str]:
    """What the person at the terminal types; the ones never asked for stay."""
    left = list(tokens)

    def getpass(_: str) -> str:
        if not left:
            raise EOFError
        return left.pop(0)

    monkeypatch.setattr(start.getpass, "getpass", getpass)
    return left


def sandbox(status: int) -> subprocess.CompletedProcess[bytes]:
    """What `exec --self-test` comes to."""
    return subprocess.CompletedProcess(["exec", "--self-test"], status)


def in_a_new_container(start: ModuleType) -> None:
    start.STARTED.unlink()


def test_the_first_start_asks_until_forgejo_knows_the_token_and_ends(
    start: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    left = answers(monkeypatch, start, "wrong", " right ")
    assert start.main(LINE) == 0
    assert left == []
    said = capsys.readouterr().out
    assert "Forgejo does not know this token. Copy it again from Unicon." in said
    assert "This machine is set up and now runs in the background." in said
    assert json.loads(start.KEPT.read_text())["token"] == "right"
    assert start.KEPT.stat().st_mode & 0o777 == 0o600

    assert start.main(LINE) == "serves one"


def test_nothing_runs_as_the_computers_root(
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """As it would where the image's first script did not start this one: it
    asks for no token, tries no box and reaches no network."""
    script.UID_MAP.write_text("         0          0 4294967295\n")
    monkeypatch.setattr(script, "check_sandbox", None)
    assert script.main(LINE) == 1
    assert "root is the computer's own" in capsys.readouterr().err
    assert not script.HOME.exists()


def test_an_updated_container_is_the_same_machine_and_asks_nothing(
    start: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers(monkeypatch, start, "right")
    start.main(LINE)
    in_a_new_container(start)

    assert start.main([]) == "serves one"


def test_a_new_machines_line_takes_the_volume_over_once_its_token_is_known(
    start: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Until then the container is no machine, never the old one."""
    answers(monkeypatch, start, "right")
    start.main(LINE)
    in_a_new_container(start)
    other = [*LINE[:3], "two", *LINE[4:]]

    assert start.main(other) == 1
    assert "No token was given. To try again, remove" in capsys.readouterr().err
    assert start.main(other) == 1
    assert "This machine is not set up. To try again" in capsys.readouterr().err

    in_a_new_container(start)
    answers(monkeypatch, start, "right")
    assert start.main(other) == 0
    assert start.main(other) == "serves two"


def test_a_second_container_on_the_volume_is_not_the_same_runner(
    start: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    left = answers(monkeypatch, start, "right")
    with start.IN_USE.open("w") as first:
        fcntl.flock(first, fcntl.LOCK_EX)
        assert start.main(LINE) == 1
    assert "Another container already grades" in capsys.readouterr().err
    assert left == ["right"]


def test_a_machine_whose_sandbox_does_not_start_never_grades(
    start: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = answers(monkeypatch, start, "right", "right")
    start.main(LINE)
    monkeypatch.setattr(start.subprocess, "run", lambda *_, **__: sandbox(1))

    with pytest.raises(SystemExit, match="1"):
        start.main(LINE)
    in_a_new_container(start)
    with pytest.raises(SystemExit, match="1"):
        start.main(LINE)
    assert left == ["right"]


def test_a_token_forgejo_refuses_is_asked_for_again(
    script: ModuleType, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(script, "measured", lambda _: (SPEC, 7))
    left = answers(monkeypatch, script, "wrong", "right")
    assert script.main(["--server", site, *LINE[2:]]) == 0
    assert left == []


def test_an_answer_cut_short_is_no_answer(script: ModuleType, site: str) -> None:
    machine = script.Machine(site, "one", "org-acme", "right")
    with pytest.raises(script.CannotStart, match="does not answer"):
        script.graded_by(machine)


def test_the_same_machines_line_moves_it_to_the_sites_new_address(
    start: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = answers(monkeypatch, start, "right", "right")
    start.main(LINE)
    in_a_new_container(start)

    moved = ["--server", "https://moved.test", "--uuid", "one", "--owner", "org-new"]
    assert start.main(moved) == 0
    assert left == ["right"]
    assert json.loads(start.KEPT.read_text()) == {
        "server": "https://moved.test",
        "uuid": "one",
        "owner": "org-new",
        "token": "right",
    }


def test_the_volume_is_held_while_the_machine_grades(
    start: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def serve(*_: object) -> int:
        with pytest.raises(start.CannotStart, match="Another container"):
            start.take_volume()
        return 0

    answers(monkeypatch, start, "right")
    start.main(LINE)
    monkeypatch.setattr(start, "serve", serve)
    assert start.main(LINE) == 0


@pytest.mark.parametrize("limit", ["2047m", "600m"])
def test_a_container_that_leaves_jobs_under_1_gb_says_so(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    monkeypatch.setattr(script, "CGROUP", tmp_path)
    monkeypatch.setattr(script, "CACHE", tmp_path)
    monkeypatch.setattr(script.setup, "memory_total", lambda: 8 * 2**30)
    (tmp_path / "memory.max").write_text(f"{int(limit[:-1]) * 2**20}\n")
    (tmp_path / "cpu.max").write_text("max 100000\n")
    with pytest.raises(script.CannotStart, match="at least 2 GB of memory"):
        script.measured()


@pytest.mark.parametrize(
    ("given", "offered", "cap"),
    [(None, 640, 250), (100, 65, 25), (2000, 640, 250)],
)
def test_a_machine_offers_no_more_disk_than_it_was_given(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    given: int | None,
    offered: int,
    cap: int,
) -> None:
    """On Docker Desktop, whose disk says it is 1 TB. The cache counts as used."""
    monkeypatch.setattr(script, "CGROUP", tmp_path)
    monkeypatch.setattr(script.setup, "memory_total", lambda: 8 * 2**30)
    monkeypatch.setattr(script.setup, "used", lambda _: 5 * 2**30)
    disk = SimpleNamespace(total=1000 * 2**30, free=895 * 2**30)
    monkeypatch.setattr(script.shutil, "disk_usage", lambda _: disk)
    (tmp_path / "memory.max").write_text("max\n")
    (tmp_path / "cpu.max").write_text("max 100000\n")
    spec, held = script.measured(given)
    assert (spec.disk_gb, held // 2**30) == (offered, cap)


def test_a_machine_given_too_little_disk_says_so(script: ModuleType) -> None:
    with pytest.raises(script.CannotStart, match="`--disk` 20 or more"):
        script.measured(19)


NEWER = "forgejo.test/unicon/primitive-exec@sha256:" + "b" * 64
RUNNER = """#!/bin/sh
echo "$$ $(tr -d ' \n' < "$3")" >> "$HOME/started-with"
trap 'touch "$HOME/ended"; exit' TERM
while :; do sleep 0.05; done
"""


def test_a_new_exec_ends_the_runner_only_once_it_has_no_job(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = tmp_path / "bin" / "forgejo-runner"
    runner.parent.mkdir()
    runner.write_text(RUNNER)
    runner.chmod(0o755)
    monkeypatch.setenv("PATH", str(runner.parent), prepend=":")
    monkeypatch.setattr(script, "ASK_EVERY", 0)
    monkeypatch.setattr(script.signal, "signal", lambda *_: None)
    script.HOME.mkdir()
    started, ended = script.HOME / "started-with", script.HOME / "ended"
    job = script.WORK / "0123456789abcdef" / "hostexecutor"

    def began(times: int) -> str:
        deadline = time.monotonic() + 10
        while not started.exists() or started.read_text().count("\n") < times:
            assert time.monotonic() < deadline, "no runner started"
            time.sleep(0.01)
        return str(started.read_text()).splitlines()[-1]

    def answered() -> Iterator[str]:
        yield f"forgejo.test/unicon/primitive-exec@{HELD}"
        assert '"mem-2gb:host"' in began(1)
        job.mkdir(parents=True)
        for _ in range(3):
            yield NEWER
        assert not ended.exists(), "the runner ended while it had a job"
        job.rmdir()
        yield NEWER
        now = began(2)
        assert '"outdated:host"' in now and "mem-2gb" not in now
        ended.unlink()
        raise script.Stopped

    answer = answered()
    monkeypatch.setattr(script, "graded_by", lambda _: next(answer))
    machine = script.Machine("http://forgejo.test", "one", "org-acme", "right")
    assert script.serve(machine, SPEC, 7) == 0
    assert ended.exists()


def test_a_machine_removed_on_the_page_ends_its_runner_and_says_so(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The runner would ask for work for ever."""
    runner = tmp_path / "bin" / "forgejo-runner"
    runner.parent.mkdir()
    refused = "failed to fetch task error=unauthenticated: unregistered runner"
    runner.write_text(
        f"#!/bin/sh\nwhile :; do echo '{refused}' >&2; sleep 0.05; done\n"
    )
    runner.chmod(0o755)
    monkeypatch.setenv("PATH", str(runner.parent), prepend=":")
    monkeypatch.setattr(script.signal, "signal", lambda *_: None)
    monkeypatch.setattr(
        script, "graded_by", lambda _: f"forgejo.test/unicon/primitive-exec@{HELD}"
    )
    script.HOME.mkdir()
    machine = script.Machine("http://forgejo.test", "one", "org-acme", "right")
    with pytest.raises(script.CannotStart, match="removed on the Machines page"):
        script.serve(machine, SPEC, 7)
    assert refused in capfd.readouterr().err


@pytest.mark.parametrize(
    ("digest", "labels"),
    [
        (
            HELD,
            [
                *("mem-1gb", "mem-2gb", "cores-1", "disk-1gb"),
                *("org-acme", SHOWN, "standard"),
            ],
        ),
        ("sha256:" + "b" * 64, [SHOWN, "standard", "outdated"]),
    ],
    ids=["current", "outdated"],
)
def test_a_machine_offers_itself_only_while_it_holds_the_exec_that_grades(
    start: ModuleType, digest: str, labels: list[str]
) -> None:
    machine = start.Machine("http://forgejo.test", "one", "org-acme", "right")
    image = f"forgejo.test/unicon/primitive-exec@{digest}"
    config: dict[str, Any] = json.loads(start.runner_config(machine, image, SPEC, 7))
    connection = config["server"]["connections"]["forgejo"]
    assert connection["labels"] == [f"{label}:host" for label in labels]
    assert config["runner"]["capacity"] == 1
    assert config["runner"]["fetch_interval"] == "1s"
    assert config["runner"]["envs"]["UNICON_EXEC_IMAGE"] == image


def test_the_readme_shows_the_line_unicon_gives() -> None:
    assert f"docker run -it {CONTAINER_FLAGS} <image> --server" in (
        MACHINE / "README.md"
    ).read_text(encoding="utf-8")

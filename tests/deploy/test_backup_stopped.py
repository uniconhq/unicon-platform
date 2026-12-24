"""`scripts/backup.py` as a process of its own, stopped or killed while restic
copies, with a stand-in for docker whose container outlives its command."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
ADDRESS = "https://unicon.test"
COPIES = 2
DOCKER = f"""\
#!/bin/sh
cd "$(dirname "$0")"
echo "$*" >> calls
case "$*" in
*config*) echo '{{"name": "unicon"}}' ;;
*"backup --json"*)
  sh -c 'sleep {COPIES}; touch saved' > /dev/null 2>&1 &
  echo $! > container
  touch copying
  wait
  echo '{{"message_type": "summary", "total_bytes_processed": 1}}' ;;
*snapshots*) echo '[{{"time": "2026-12-23T20:00:00Z", "hostname": "{ADDRESS}"}}]' ;;
*"rm --force"*)
  kill "$(cat container)" || {{ echo "No such container" >&2; exit 1; }} ;;
esac
"""
START = "up -d --wait --no-recreate backend forgejo garage"


class Server:
    def __init__(self, folder: Path) -> None:
        self.deploy, self.bin = folder / "deploy", folder / "bin"
        self.store, self.password = folder / "store", folder / "password"
        for name in ("scripts", "bootstrap"):
            shutil.copytree(DEPLOY / name, self.deploy / name)
        (self.deploy / ".env").write_text(f"UNICON_PUBLIC_URL={ADDRESS}\n")
        (self.deploy / ".env.generated").touch()
        self.store.mkdir()
        (self.store / "config").touch()
        self.password.touch()
        self.bin.mkdir()
        (self.bin / "docker").write_text(DOCKER)
        (self.bin / "docker").chmod(0o755)

    def backup(self, *arguments: str) -> subprocess.Popen[str]:
        given = [f"--store={self.store}", f"--password-file={self.password}"]
        return subprocess.Popen(
            [sys.executable, "scripts/backup.py", *given, *arguments],
            cwd=self.deploy,
            env=os.environ | {"PATH": f"{self.bin}:{os.environ['PATH']}"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def copying(self) -> subprocess.Popen[str]:
        """A backup in the middle of its copy."""
        running = self.backup()
        deadline = time.monotonic() + 20
        while not (self.bin / "copying").exists():
            assert time.monotonic() < deadline and running.poll() is None
            time.sleep(0.05)
        return running

    def calls(self) -> list[str]:
        return (self.bin / "calls").read_text().splitlines()

    def saved(self) -> bool:
        """Whether a copy is in the store, once one would be."""
        time.sleep(COPIES + 0.5)
        return (self.bin / "saved").exists()


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    yield Server(tmp_path)


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_backup_that_is_stopped_saves_nothing_and_starts_the_site(
    server: Server, how: signal.Signals
) -> None:
    running = server.copying()

    running.send_signal(how)

    said, _ = running.communicate(timeout=20)
    assert running.returncode != 0, said
    *_, ended, started = server.calls()
    assert "rm --force unicon-backup-copy" in ended
    assert START in started
    assert not server.saved()


def test_only_one_backup_runs_at_a_time(server: Server) -> None:
    first = server.copying()
    before = server.calls()

    second = server.backup()

    said, _ = second.communicate(timeout=20)
    assert said == "backup failed: another backup is running\n"
    assert second.returncode == 1
    assert not [call for call in server.calls()[len(before) :] if "up -d" in call]
    assert first.wait(20) == 0


def test_what_a_killed_backup_left_paused_is_started_by_resume(server: Server) -> None:
    assert ran(server.backup("--resume")) == 0
    assert not (server.bin / "calls").exists()
    first = server.copying()
    assert ran(server.backup("--resume")) == 0
    first.kill()
    first.communicate()
    assert not [call for call in server.calls() if "up -d" in call]

    assert ran(server.backup("--resume")) == 1  # so that systemd mails it

    *_, ended, started = server.calls()
    assert "rm --force unicon-backup-copy" in ended and START in started
    assert not server.saved()
    calls = len(server.calls())
    assert ran(server.backup("--resume")) == 0
    assert len(server.calls()) == calls


def ran(started: subprocess.Popen[str]) -> int:
    started.communicate(timeout=20)
    return started.returncode

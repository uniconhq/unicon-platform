"""A Standard grading machine on the running stack, in its dev runner's place.

With `UNICON_E2E_STANDARD=1` every end-to-end test is graded on one. It is
started as "Add machine" says to, and given what only a laptop's stack needs:
the HTTP proxy that finds `forgejo.localhost` (compose.dev.yaml).
"""

from __future__ import annotations

import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from bootstrap import envfile, runners
from bootstrap.compose import Compose
from bootstrap.forgejo import Forgejo
from tests.e2e.stack import DEPLOY

ASKED = os.environ.get("UNICON_E2E_STANDARD") == "1"
needs_standard = pytest.mark.skipif(
    not ASKED, reason="UNICON_E2E_STANDARD is not 1, so the dev runner grades"
)
FLAGS = [
    *("--restart", "unless-stopped"),
    *("--security-opt", "seccomp=unconfined"),
    *("--security-opt", "apparmor=rootlesskit"),
]
"""The line's own (forge/domain/machines.py), but for its name and its volume,
which are the test's, so that a real machine on this computer is left alone."""
ONLINE_SECONDS = 90


class Machine:
    def __init__(self) -> None:
        self.name = f"unicon-e2e-{secrets.token_hex(4)}"
        self._stack = Compose(DEPLOY, ["compose.yaml", "compose.dev.yaml"])
        self._env = envfile.load(DEPLOY / ".env")
        self._forgejo = Forgejo(self._stack, "forgejo")

    def set_up(self) -> None:
        """Run its line, answering with the token when it asks."""
        token = runners.new_secret()
        runners.register(self._forgejo, token, self.name, ["new"])
        self._docker(
            "run",
            "--interactive",
            f"--name={self.name}",
            f"--volume={self.name}:/cache",
            *FLAGS,
            f"--network={self._stack.project()}_grading",
            "--env=http_proxy=http://forgejo-proxy:8888",
            self._env["UNICON_STANDARD_IMAGE"],
            f"--server={self._env['FORGEJO_PUBLIC_URL']}",
            f"--uuid={runners.uuid_of(token)}",
            f"--owner={runners.OURS}",
            given=f"{token}\n",
        )
        self.wait_online()

    def wait_online(self) -> None:
        deadline = time.monotonic() + ONLINE_SECONDS
        while self._status() not in {"idle", "active"}:
            assert time.monotonic() < deadline, self._docker("logs", self.name)
            time.sleep(1)

    def restart(self) -> None:
        self._docker("restart", self.name)
        self.wait_online()

    def sh(self, script: str) -> str:
        return self._docker("exec", self.name, "sh", "-euc", script)

    def remove(self) -> None:
        self._docker("rm", "--force", self.name)
        self._docker("volume", "rm", "--force", self.name)

    def _status(self) -> str:
        """Forgejo's word for it: `offline`, `idle` or `active`."""
        status, listed = self._forgejo.api(
            "GET",
            "/admin/actions/runners?limit=50",
            token=self._env["UNICON_FORGEJO_ADMIN_TOKEN"],
        )
        assert status == 200, listed
        return next(str(one["status"]) for one in listed if one["name"] == self.name)

    @staticmethod
    def _docker(*arguments: str, given: str | None = None) -> str:
        done = subprocess.run(
            ["docker", *arguments], input=given, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        return done.stdout


@contextmanager
def standard_machine() -> Iterator[Machine]:
    dev_runner = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.dev.yaml"]
    dev_runner += ["--profile", "app"]
    subprocess.run([*dev_runner, "stop", "runner-exec"], cwd=DEPLOY, check=True)
    machine = Machine()
    try:
        machine.set_up()
        yield machine
    finally:
        machine.remove()
        subprocess.run([*dev_runner, "start", "runner-exec"], cwd=DEPLOY, check=True)

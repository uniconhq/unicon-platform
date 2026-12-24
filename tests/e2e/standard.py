"""A Standard grading machine on the running stack, in its dev runner's place.

With `UNICON_E2E_STANDARD=1` every end-to-end test is graded on one. It is
started as "Add machine" says to, and on a laptop's stack given what only that
needs: the HTTP proxy that finds `forgejo.localhost` (compose.services.dev.yaml).
`UNICON_E2E_APPARMOR` is the profile it starts with, `unconfined` where the
computer has none named `rootlesskit` (machine/README.md).
"""

from __future__ import annotations

import os
import secrets
import shlex
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from bootstrap import runners
from bootstrap.compose import Compose
from bootstrap.forgejo import Forgejo
from tests.e2e.stack import COMPOSE, DEPLOY

ASKED = os.environ.get("UNICON_E2E_STANDARD") == "1"
needs_standard = pytest.mark.skipif(
    not ASKED, reason="UNICON_E2E_STANDARD is not 1, so the dev runner grades"
)
APPARMOR = os.environ.get("UNICON_E2E_APPARMOR", "rootlesskit")
FLAGS = [
    *("--restart", "unless-stopped"),
    *("--security-opt", "seccomp=unconfined"),
    *("--security-opt", f"apparmor={APPARMOR}"),
    *("--security-opt", "systempaths=unconfined"),
]
"""The line's own (backend/unicon/domain/machines.py), but for its name and its volume,
which are the test's, so that a real machine on this computer is left alone."""
ONLINE_SECONDS = 90
FILES = [COMPOSE[n + 1] for n, word in enumerate(COMPOSE) if word == "-f"]
DEV = "compose.dev.yaml" in FILES


class Machine:
    def __init__(self) -> None:
        self._stack = Compose(DEPLOY, FILES)
        self.name = f"{self._stack.project()}-e2e-{secrets.token_hex(4)}"
        self.network = f"{self._stack.project()}_grading" if DEV else "bridge"
        self._env = self._stack.settings()
        self._forgejo = Forgejo(self._stack, "forgejo")

    def set_up(self) -> None:
        """Run its line, answering with the token when it asks."""
        token = runners.new_secret()
        runners.register(self._forgejo, token, self.name, ["new"])
        self._start(
            [
                self._env["UNICON_STANDARD_IMAGE"],
                f"--server={self._env['FORGEJO_PUBLIC_URL']}",
                f"--uuid={runners.uuid_of(token)}",
                f"--owner={runners.OURS}",
            ],
            token,
        )
        self.wait_online()

    def join(self, line: str, token: str) -> None:
        """Run the line an org's "Add machine" gave, under this machine's name.
        Only the org's own Machines page says when it is online."""
        words = shlex.split(line)
        image = next(n for n, word in enumerate(words) if "/standard@" in word)
        self._start(words[image:], token)

    def _start(self, image: list[str], token: str) -> None:
        self._docker(
            "run",
            "--interactive",
            f"--name={self.name}",
            f"--volume={self.name}:/cache",
            *FLAGS,
            f"--network={self.network}",
            *(["--env=http_proxy=http://forgejo-proxy:8888"] if DEV else []),
            *image,
            given=f"{token}\n",
        )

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
    dev_runner = ["docker", "compose", "-f", "compose.dev.yaml"]
    dev_runner += ["--profile", "app"]
    subprocess.run([*dev_runner, "stop", "runner-exec"], cwd=DEPLOY, check=True)
    machine = Machine()
    try:
        machine.set_up()
        yield machine
    finally:
        machine.remove()
        subprocess.run([*dev_runner, "start", "runner-exec"], cwd=DEPLOY, check=True)

"""Running docker compose from Python.

Nothing here puts the command line in an error or a log: some of these calls
carry a password as an argument.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bootstrap import envfile

SITE = "compose.yaml"
DEVELOPMENT = "compose.dev.yaml"


class ComposeFailed(Exception):
    """A docker compose command exited non-zero."""


class Compose:
    def __init__(self, project_dir: Path, files: Sequence[str]) -> None:
        self._project_dir = project_dir
        self._files = list(files)
        self.development = any(Path(file).name == DEVELOPMENT for file in files)
        self.generated = project_dir / (
            envfile.GENERATED_FOR_DEVELOPMENT if self.development else envfile.GENERATED
        )

    def settings(self) -> dict[str, str]:
        """What the site runs on: the operator's settings and bootstrap's."""
        return envfile.load(self.generated) | envfile.chosen(self._project_dir)

    def make_readable(self) -> None:
        """Compose reads none of its files while the generated one is missing."""
        self.generated.touch(mode=0o600)

    def _compose_command(self, arguments: Sequence[str]) -> list[str]:
        command = ["docker", "compose"]
        for file in self._files:
            command += ["-f", file]
        return command + list(arguments)

    def _run(
        self, description: str, command: Sequence[str], stdin: str | None = None
    ) -> str:
        """Bytes in and bytes out. A text pipe on Windows would put a carriage
        return at the end of every line curl reads.
        """
        completed = subprocess.run(
            command,
            cwd=self._project_dir,
            input=stdin.encode("utf-8") if stdin is not None else None,
            capture_output=True,
        )
        if completed.returncode != 0:
            raise ComposeFailed(
                f"docker {description} exited {completed.returncode}\n"
                f"{completed.stderr.decode('utf-8', 'replace').strip()}"
            )
        return completed.stdout.decode("utf-8", "replace")

    def up(
        self, *services: str, force_recreate: bool = False, wait: bool = False
    ) -> None:
        """`force_recreate` makes a new container even when compose sees no
        change, and leaves the services' dependencies as they are."""
        options = ["--force-recreate", "--no-deps"] if force_recreate else []
        options += ["--wait"] if wait else []
        self._run(
            f"compose up {' '.join(services)}",
            self._compose_command(["up", "-d", *options, *services]),
        )

    def execute(
        self,
        service: str,
        *arguments: str,
        user: str | None = None,
        stdin: str | None = None,
    ) -> str:
        """`stdin` is how anything secret should be passed, so a password in a
        SQL statement never becomes an argument."""
        options = ["-T"] + (["-u", user] if user else [])
        return self._run(
            f"compose exec {service} {arguments[0] if arguments else ''}".strip(),
            self._compose_command(["exec", *options, service, *arguments]),
            stdin=stdin,
        )

    def project(self) -> str:
        """The compose project's name, which prefixes its volumes."""
        self.make_readable()
        document = self._run(
            "compose config",
            self._compose_command(["config", "--no-interpolate", "--format", "json"]),
        )
        return str(json.loads(document)["name"])

    def is_running(self, service: str) -> bool:
        return bool(self._ps(service, include_stopped=False))

    def container_id(self, service: str) -> str | None:
        """Running or stopped. A recreated container has a new id."""
        for row in self._ps(service, include_stopped=True):
            return str(row["ID"])
        return None

    def address(self, service: str) -> str:
        """On the project's own network, which this machine reaches."""
        container = self.container_id(service)
        assert container is not None
        network = f"{self.project()}_default"
        found = self._run(
            f"inspect {service}",
            [
                "docker",
                "inspect",
                "--format",
                f'{{{{(index .NetworkSettings.Networks "{network}").IPAddress}}}}',
                container,
            ],
        )
        return found.strip()

    def volume_exists(self, name: str) -> bool:
        """The name is the full one Docker holds, with the project prefix."""
        listing = self._run(
            "volume ls", ["docker", "volume", "ls", "--format", "{{.Name}}"]
        )
        return name in listing.split()

    def how_to_remove(self) -> str:
        """By name and away from the compose files, which Compose reads only with
        every secret there."""
        return f"(cd / && docker compose -p {self.project()} down -v)"

    def _ps(self, service: str, include_stopped: bool) -> list[dict[str, Any]]:
        arguments = ["ps", "--format", "json"]
        if include_stopped:
            arguments.append("--all")
        listing = self._run(
            f"compose ps {service}", self._compose_command([*arguments, service])
        )
        return [json.loads(line) for line in listing.splitlines() if line.strip()]

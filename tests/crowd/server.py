"""The site's server from the inside: its containers, and what its databases
hold."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from tests.e2e.stack import COMPOSE, DEPLOY
from tests.e2e.standard import DEV, Machine


def run(*command: str) -> str:
    done = subprocess.run(command, cwd=DEPLOY, capture_output=True, text=True)
    assert done.returncode == 0, f"{command[:9]}: {done.stderr[-1000:]}"
    return done.stdout


def compose(*arguments: str) -> str:
    return run(*COMPOSE, *arguments)


def lines_of(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines()]


def project() -> str:
    return str(lines_of(compose("ps", "--format", "json"))[0]["Project"])


def on_desktop() -> bool:
    """Whether Docker Desktop runs the site, on a disk every project shares."""
    system = run("docker", "info", "--format", "{{.OperatingSystem}}")
    return "Docker Desktop" in system


def others() -> list[str]:
    """What runs on this Docker and is not of this site: neither its own nor a
    registry its images came from (`scripts/build-images.py`)."""
    form = '{{.Names}} {{.Image}} {{.Label "com.docker.compose.project"}}'
    site, found = project(), []
    for line in run("docker", "ps", "--format", form).splitlines():
        name, image, of = line.split(" ")
        mine = of == site if of else name.startswith(f"{site}-")
        if not mine and not image.startswith("registry:"):
            found.append(name)
    return found


def rows(select: str, database: str = "unicon") -> list[dict[str, Any]]:
    """What `select` finds."""
    asked = f"select coalesce(json_agg(found), '[]') from ({select}) found"
    return list(json.loads(sql(asked, database)))


def sql(statement: str, database: str = "unicon") -> str:
    into = ["exec", "-T", "postgres", "psql", "-U", "postgres", "-d", database]
    return compose(*into, "-v", "ON_ERROR_STOP=1", "-Atc", statement)


def one_of(values: Sequence[object]) -> str:
    """`values` as SQL's list. They are ids of the site's own making."""
    return "(" + ", ".join(f"'{each}'" for each in values) + ")"


@contextmanager
def machines(count: int) -> Iterator[list[Machine]]:
    """This many Standard machines grade in the dev runner's place; with 0, what
    grades is left as it is."""
    made: list[Machine] = []
    if count and DEV:
        compose("stop", "runner-exec")
    try:
        for _ in range(count):
            made.append(Machine())
            made[-1].set_up()
        yield made
    finally:
        for machine in made:
            machine.remove()
        if count and DEV:
            compose("start", "runner-exec")

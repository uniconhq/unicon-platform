"""What the site's server is doing meanwhile, every few seconds: each container's
memory and processor, the databases' connections and the queue for the machines."""

from __future__ import annotations

import csv
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from tests.crowd import server

EVERY = 5.0
UNITS = {"KiB": 1 / 1024, "MiB": 1.0, "GiB": 1024.0, "B": 1 / 1024**2}
WAITING = """
select count(*) filter (where status = 'queued') as "gradings queued",
       count(*) filter (where status = 'dispatched') as "gradings dispatched",
       count(*) filter (where status = 'running') as "gradings running"
from gradings where status in ('queued', 'dispatched', 'running')
"""
CONNECTIONS = """
select count(*) as "connections, all",
       count(*) filter (where datname = 'unicon') as "connections, unicon",
       count(*) filter (where datname = 'unicon' and state <> 'idle')
           as "connections, unicon, busy",
       count(*) filter (where datname = 'forgejo') as "connections, forgejo"
from pg_stat_activity where datname is not null
"""


def megabytes(used: str) -> float:
    """`212.3MiB / 7.746GiB`, as Docker writes it."""
    number = used.partition(" / ")[0]
    unit = next(unit for unit in UNITS if number.endswith(unit))
    return float(number.removesuffix(unit)) * UNITS[unit]


def sample(project: str) -> dict[str, float]:
    found: dict[str, float] = {}
    for one in [*server.rows(WAITING), *server.rows(CONNECTIONS)]:
        found |= one
    stats = server.run("docker", "stats", "--no-stream", "--format", "json")
    for each in server.lines_of(stats):
        if each["Name"].startswith(f"{project}-"):
            name = each["Name"].removeprefix(f"{project}-")
            found[f"memory of {name}, MB"] = megabytes(each["MemUsage"])
            found[f"processor of {name}, %"] = float(each["CPUPerc"].removesuffix("%"))
    return found


def restarts(project: str) -> dict[str, str]:
    """When each container last started: one that was killed for its memory and
    came back by itself shows as another time."""
    names = server.run("docker", "ps", "-a", "--format", "{{.Names}}").split()
    mine = [name for name in names if name.startswith(f"{project}-")]
    form = "{{.Name}} {{.State.StartedAt}}"
    found = server.run("docker", "inspect", "--format", form, *mine)
    return {name: at for name, at in (line.split() for line in found.splitlines())}


@contextmanager
def measuring(file: Path) -> Iterator[dict[str, float]]:
    """The most of each so far, every sample written to `file`."""
    most: dict[str, float] = {}
    project, over = server.project(), threading.Event()

    def watch() -> None:
        with file.open("a", newline="") as out:
            written = csv.writer(out)
            while not over.wait(EVERY):
                at = round(time.time())
                try:
                    found = sample(project)
                except AssertionError as failed:
                    print(f"not measured: {failed}", flush=True)
                    continue
                for what, value in found.items():
                    written.writerow([at, what, round(value, 1)])
                    most[what] = max(most.get(what, 0), value)
                out.flush()

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield most
    finally:
        over.set()
        watcher.join(60)

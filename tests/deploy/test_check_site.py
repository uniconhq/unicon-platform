"""`scripts/check-site.py` names each problem, and none on a healthy site, with
a stand-in for what docker, Unicon, Forgejo and Garage answer."""

from __future__ import annotations

import json
import os
from collections import namedtuple
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from types import ModuleType
from typing import Any, Self

import pytest

from bootstrap.compose import ComposeFailed
from tests.deploy.test_backup import script

NOW = datetime.now(UTC)
MIDNIGHT = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
NEVER = "0001-01-01T00:00:00Z"
Usage = namedtuple("Usage", "total used")


class Clock(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls.fromtimestamp(NOW.timestamp(), tz)


class Site:
    """A healthy one, until a test changes what it answers."""

    def __init__(self, folder: Path) -> None:
        self.containers = {
            service: {"Service": service, "State": "running", "Health": "healthy"}
            for service in (
                *("backend", "frontend", "forgejo", "postgres", "garage", "proxy"),
            )
        }
        self.status: dict[str, Any] | None = {
            "machines": [self.machine("Lab PC 1"), self.machine("Laptop", org="acme")],
            "waiting": 3,
            "waiting_since": str(NOW - timedelta(minutes=9)),
            "overdue": 0,
        }
        self.tasks = [
            {
                "name": name,
                "next": (MIDNIGHT + timedelta(days=1)).isoformat(),
                "prev": MIDNIGHT.isoformat(),
            }
            for name in ("gc_lfs", "cleanup_actions")
        ]
        self.started = MIDNIGHT - timedelta(days=3)
        self.old_job_files = ""
        self.garage_clean_up = NOW.date().isoformat()
        self.disk_used = 54
        self.backups = [NOW - timedelta(hours=27), NOW - timedelta(hours=3)]
        self.nightly_failed = False
        self.paused = folder / "paused"
        self.backup_runs = False
        self.starts = True

    def resume_if_left_paused(self) -> bool:
        if self.backup_runs or not self.paused.exists():
            return False
        if not self.starts:
            raise ComposeFailed("exited 1\nno such image")
        self.paused.unlink()
        return True

    @staticmethod
    def settings() -> dict[str, str]:
        return {}

    @staticmethod
    def machine(name: str, **given: Any) -> dict[str, Any]:
        return {"name": name, "org": None, "online": True, "outdated": False} | given

    def project(self) -> str:
        return "unicon"

    def compose(self, *arguments: str) -> str:
        assert "ps" in arguments
        return "\n".join(json.dumps(row) for row in self.containers.values())

    def docker(self, *arguments: str) -> str:
        return {
            "info": "/nowhere/docker\n",
            "inspect": self.started.isoformat() + "\n",
        }[arguments[0]]

    def container_id(self, service: str) -> str:
        return service

    def execute(self, service: str, *command: str, stdin: str | None = None) -> str:
        if self.containers[service]["State"] != "running":
            raise ComposeFailed(f'exited 1\nservice "{service}" is not running')
        return {
            "unicon": json.dumps(self.status),
            "curl": json.dumps(self.tasks) + "\n200",
            "find": self.old_job_files,
            "/garage": f"d90c  lifecycle-last-completed  {self.garage_clean_up}\n",
        }[command[0]]


@pytest.fixture
def site(tmp_path: Path) -> Site:
    return Site(tmp_path)


@pytest.fixture
def check(site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = script("check-site", monkeypatch)

    class Store:
        def __init__(self, *_: object) -> None: ...

        def times(self) -> list[datetime]:
            return site.backups

    monkeypatch.setattr(module, "DEPLOY", tmp_path)
    monkeypatch.setattr(module, "datetime", Clock)
    monkeypatch.setattr(module, "Site", lambda *_: site)
    monkeypatch.setattr(module, "Store", Store)
    monkeypatch.setattr(module, "nightly_failed", lambda: site.nightly_failed)
    monkeypatch.setattr(
        module.shutil, "disk_usage", lambda _: Usage(100, site.disk_used)
    )
    return module


def test_a_healthy_busy_site_has_no_problem(
    check: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check.main([]) == 0

    assert capsys.readouterr().out == (
        "No problems\n\n"
        "Fine: Unicon, Unicon's pages, Forgejo, database, file storage, proxy, "
        "2 machines, 3 gradings waiting, disk (54% full), "
        "last backup 3 hours ago, Forgejo's clean-ups, Garage's clean-up\n"
    )


def stop(service: str) -> Callable[[Site], None]:
    return lambda site: site.containers[service].update(State="exited", Health="")


def change(**given: Any) -> Callable[[Site], None]:
    return lambda site: vars(site).update(given)


def status(**given: Any) -> Callable[[Site], None]:
    return lambda site: (site.status or {}).update(given)


@pytest.mark.parametrize(
    ("cause", "named"),
    [
        (stop("frontend"), ["Unicon's pages is stopped."]),
        (stop("proxy"), ["Proxy is stopped."]),
        (stop("postgres"), ["Database is stopped."]),
        (
            stop("backend"),
            [
                "Unicon is stopped.",
                'Grading could not be checked: service "backend" is not running',
            ],
        ),
        (
            stop("garage"),
            [
                "File storage is stopped.",
                "Garage's clean-up could not be checked: "
                'service "garage" is not running',
            ],
        ),
        (
            lambda site: site.containers["forgejo"].update(Health="unhealthy"),
            ["Forgejo does not answer."],
        ),
        (
            lambda site: site.containers["backend"].update(State="restarting"),
            [
                "Unicon is restarting.",
                'Grading could not be checked: service "backend" is not running',
            ],
        ),
        (lambda site: site.containers.pop("proxy"), ["Proxy is not there."]),
        (
            status(
                machines=[
                    Site.machine("Lab PC 1", online=False),
                    Site.machine("Laptop", org="acme", outdated=True),
                ]
            ),
            [
                "Lab PC 1 is offline.",
                "Laptop of acme takes no gradings until it is updated.",
            ],
        ),
        (
            status(machines=None),
            ["Forgejo did not say which grading machines there are."],
        ),
        (
            status(waiting=34, waiting_since=str(NOW - timedelta(minutes=12))),
            ["34 gradings are waiting, the oldest for 12 minutes."],
        ),
        (
            status(waiting=1, waiting_since=str(NOW - timedelta(minutes=11))),
            ["1 grading is waiting, the oldest for 11 minutes."],
        ),
        (status(overdue=2), ["2 gradings run past the time limit."]),
        (change(disk_used=81), ["The disk is 81% full."]),
        (change(backups=[]), ["There is no backup."]),
        (
            change(backups=[NOW - timedelta(hours=31)]),
            ["The last backup is 31 hours old."],
        ),
        (
            change(nightly_failed=True),
            [
                "The nightly backup failed: "
                "journalctl -u unicon-backup.service says why."
            ],
        ),
        (
            lambda site: site.tasks[0].update(next=NEVER, prev=NEVER),
            ["Forgejo's clean-up of unused large files is not scheduled."],
        ),
        (
            lambda site: site.tasks[1].update(prev=NEVER),
            ["Forgejo's clean-up of old job files did not run."],
        ),
        (
            change(old_job_files="/a\n/b\n"),
            ["Forgejo has 2 job files older than two days."],
        ),
        (
            change(garage_clean_up="2026-01-01"),
            ["Garage last removed abandoned uploads: 2026-01-01."],
        ),
        (
            change(garage_clean_up="never"),
            ["Garage last removed abandoned uploads: never."],
        ),
    ],
)
def test_it_names_each_problem(
    site: Site,
    check: ModuleType,
    capsys: pytest.CaptureFixture[str],
    cause: Callable[[Site], None],
    named: list[str],
) -> None:
    cause(site)

    assert check.main([]) == 1

    count, *problems = capsys.readouterr().out.split("\n\n")[0].splitlines()
    assert problems == [f"- {each}" for each in named]
    assert count == f"{len(named)} problem{'' if len(named) == 1 else 's'}"


def test_a_clean_up_forgejo_was_restarted_since_is_no_problem(
    site: Site, check: ModuleType
) -> None:
    site.started = NOW
    for task in site.tasks:
        task["prev"] = NEVER

    assert check.main([]) == 0


@pytest.mark.parametrize(
    ("starts", "says"),
    [
        (True, "- A backup was cut off. The site was still paused: it runs again."),
        (False, "- A backup was cut off, and the site does not start again: no such"),
    ],
)
def test_a_site_that_a_backup_left_paused_is_started_and_told_of(
    site: Site,
    check: ModuleType,
    capsys: pytest.CaptureFixture[str],
    starts: bool,
    says: str,
) -> None:
    site.paused.touch()
    site.starts = starts

    assert check.main([]) == 1

    assert says in capsys.readouterr().out


@pytest.mark.parametrize(("minutes", "ends"), [(59, 0), (90, 1)])
def test_a_site_paused_by_a_running_backup_is_a_problem_after_an_hour(
    site: Site,
    check: ModuleType,
    capsys: pytest.CaptureFixture[str],
    minutes: int,
    ends: int,
) -> None:
    site.paused.touch()
    since = NOW.timestamp() - 60 * minutes
    os.utime(site.paused, (since, since))
    site.backup_runs = True
    site.containers["backend"]["State"] = "exited"

    assert check.main([]) == ends

    said = capsys.readouterr().out
    assert ("paused for 90 minutes" if ends else "has the site paused.") in said

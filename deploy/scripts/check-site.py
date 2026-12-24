"""Say what is wrong with the site, in plain text. It ends with 0 when all is
well and with 1 when something is not:

    uv run scripts/check-site.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))

from bootstrap.backups import FAILURES, Site, Store, arguments  # noqa: E402
from bootstrap.forgejo import Forgejo, ForgejoError  # noqa: E402

SERVICES = {
    "backend": "Unicon",
    "frontend": "Unicon's pages",
    "forgejo": "Forgejo",
    "postgres": "database",
    "garage": "file storage",
    "proxy": "proxy",
}
LONGEST_WAIT = timedelta(minutes=10)
FULLEST_DISK = 80
OLDEST_BACKUP = timedelta(hours=24)
LONGEST_PAUSE = timedelta(hours=1)
BACKUP_UNIT = "unicon-backup.service"
MACHINES_UNKNOWN = "Forgejo did not say which grading machines there are."
DAILY_AT_FORGEJO = {
    "gc_lfs": "unused large files",
    "cleanup_actions": "old job files",
}

Found = tuple[list[str], str]
"""The problems, and what to say when there are none."""


def main(argv: list[str] | None = None) -> int:
    parser = arguments("Say what is wrong with the site.")
    options = parser.parse_args(argv)
    site = Site(DEPLOY, options.file)

    problems = left_paused(site)
    if site.paused.exists() and not problems:
        print("A backup has the site paused.")
        return 0

    checks: dict[str, Callable[[], Found]] = {
        "The services": lambda: services(site),
        "Grading": lambda: grading(site),
        "The disk": lambda: disk(site),
        "The last backup": lambda: last_backup(
            Store(site.project(), options.store, options.password_file)
        ),
        "Forgejo's clean-ups": lambda: forgejo_clean_ups(site),
        "Garage's clean-up": lambda: garage_clean_up(site),
    }
    fine: list[str] = []
    for name, check in checks.items():
        try:
            wrong, well = check()
        except (*FAILURES, ForgejoError) as failure:
            reason = str(failure).splitlines()[-1]
            wrong, well = [f"{name} could not be checked: {reason}"], ""
        problems += wrong
        if not wrong:
            fine.append(well)

    print(report(problems, fine))
    return 1 if problems else 0


def left_paused(site: Site) -> list[str]:
    """Starts the site when a backup was cut off while it was paused."""
    try:
        if site.resume_if_left_paused():
            return ["A backup was cut off. The site was still paused: it runs again."]
        if site.paused.exists():
            since = datetime.fromtimestamp(site.paused.stat().st_mtime, UTC)
            paused = datetime.now(UTC) - since
            if paused > LONGEST_PAUSE:
                minutes = paused // timedelta(minutes=1)
                return [f"A backup has had the site paused for {minutes} minutes."]
    except FAILURES as failure:
        reason = str(failure).splitlines()[-1]
        return [f"A backup was cut off, and the site does not start again: {reason}"]
    return []


def report(problems: list[str], fine: list[str]) -> str:
    count = counted(len(problems), "problem", "problems")
    lines = [count if problems else "No problems", *(f"- {each}" for each in problems)]
    return "\n".join([*lines, "", f"Fine: {', '.join(fine) or 'nothing'}"])


def counted(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def services(site: Site) -> Found:
    listing = site.compose("--profile", "app", "ps", "--all", "--format", "json")
    found = {row["Service"]: state_of(row) for row in rows(listing)}
    states = {service: found.get(service, "is not there") for service in SERVICES}
    problems = [
        f"{name[0].upper()}{name[1:]} {states[service]}."
        for service, name in SERVICES.items()
        if states[service] != "answers"
    ]
    return problems, ", ".join(SERVICES.values())


def state_of(row: dict[str, Any]) -> str:
    if row["State"] in {"restarting", "paused"}:
        return f"is {row['State']}"
    if row["State"] != "running":
        return "is stopped"
    if row["Health"] == "starting":
        return "is still starting"
    return "answers" if row["Health"] == "healthy" else "does not answer"


def grading(site: Site) -> Found:
    status = json.loads(site.execute("backend", "unicon", "status"))
    problems = []
    if status["machines"] is None:
        problems.append(MACHINES_UNKNOWN)
    for machine in status["machines"] or []:
        name = machine["name"] + (f" of {machine['org']}" if machine["org"] else "")
        if not machine["online"]:
            problems.append(f"{name} is offline.")
        elif machine["outdated"]:
            problems.append(f"{name} takes no gradings until it is updated.")
    if status["waiting"]:
        since = datetime.fromisoformat(status["waiting_since"])
        waited = datetime.now(UTC) - since
        if waited > LONGEST_WAIT:
            problems.append(
                f"{counted(status['waiting'], 'grading is', 'gradings are')} waiting, "
                f"the oldest for {waited // timedelta(minutes=1)} minutes."
            )
    if status["overdue"]:
        overdue = counted(status["overdue"], "grading runs", "gradings run")
        problems.append(f"{overdue} past the time limit.")
    machines = counted(len(status["machines"] or []), "machine", "machines")
    waiting = counted(status["waiting"], "grading", "gradings")
    return problems, f"{machines}, {waiting} waiting"


def disk(site: Site) -> Found:
    root = Path(site.docker("info", "--format", "{{.DockerRootDir}}").strip())
    # Docker Desktop's is inside its own virtual machine.
    usage = shutil.disk_usage(root if root.exists() else DEPLOY)
    full = round(100 * usage.used / usage.total)
    return (
        [f"The disk is {full}% full."] if full > FULLEST_DISK else [],
        f"disk ({full}% full)",
    )


def last_backup(store: Store) -> Found:
    times = store.times()
    if not times:
        return ["There is no backup."], ""
    age = datetime.now(UTC) - max(times)
    hours = age // timedelta(hours=1)
    problems = []
    if age > OLDEST_BACKUP:
        problems.append(f"The last backup is {hours} hours old.")
    if nightly_failed():
        problems.append(
            f"The nightly backup failed: journalctl -u {BACKUP_UNIT} says why."
        )
    return problems, f"last backup {hours} hours ago"


def nightly_failed() -> bool:
    if shutil.which("systemctl") is None:
        return False
    asked = ["systemctl", "is-failed", "--quiet", BACKUP_UNIT]
    return subprocess.run(asked).returncode == 0


def forgejo_clean_ups(site: Site) -> Found:
    """Forgejo forgets when each last ran as it restarts, so a missed one is
    seen only until then."""
    token = site.settings().get("UNICON_FORGEJO_ADMIN_TOKEN", "")
    status, answer = Forgejo(site, "forgejo").api(
        "GET", "/admin/cron?limit=50", token=token
    )
    if status != 200:
        raise ForgejoError(f"Forgejo answered {status}")
    tasks = {task["name"]: task for task in answer}
    started = started_at(site, "forgejo")
    now = datetime.now(UTC)
    problems = []
    for name, removes in DAILY_AT_FORGEJO.items():
        coming, ran = (
            datetime.fromisoformat(tasks[name][key]) for key in ("next", "prev")
        )
        if coming < now:
            problems.append(f"Forgejo's clean-up of {removes} is not scheduled.")
        elif max(ran, started) < coming - timedelta(days=1):
            problems.append(f"Forgejo's clean-up of {removes} did not run.")

    # A job's files expire after a day, and go at the midnight after that.
    found = site.execute(
        *("forgejo", "find", "/data/gitea/actions_artifacts"),
        *("-type", "f", "-mtime", "+1"),
    )
    if old := len(found.splitlines()):
        problems.append(f"Forgejo has {old} job files older than two days.")
    return problems, "Forgejo's clean-ups"


def started_at(site: Site, service: str) -> datetime:
    container = site.container_id(service) or service
    asked = ("inspect", "--format", "{{.State.StartedAt}}", container)
    return datetime.fromisoformat(site.docker(*asked).strip())


def garage_clean_up(site: Site) -> Found:
    """Garage writes the day down once it has gone through every bucket."""
    asked = ("/garage", "worker", "get", "lifecycle-last-completed")
    last = site.execute("garage", *asked).split()[-1]
    today = datetime.now(UTC).date()
    ran = last in {today.isoformat(), (today - timedelta(days=1)).isoformat()}
    return (
        [] if ran else [f"Garage last removed abandoned uploads: {last}."],
        "Garage's clean-up",
    )


def rows(listing: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in listing.splitlines() if line.strip()]


if __name__ == "__main__":
    raise SystemExit(main())

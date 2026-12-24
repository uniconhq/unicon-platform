"""A whole contest: everyone arrives within a minute, most hand in as it closes,
and all then watch the leaderboard while the machines catch up."""

from __future__ import annotations

import csv
import os
import subprocess
import sys
import time
from pathlib import Path

from tests.crowd import contest as contests
from tests.crowd import server
from tests.crowd.ledger import Ledger, check, said
from tests.e2e import stack
from tests.load import marks, phases
from tests.load.common import crowd_of, folder_of
from tests.load.marks import Mark
from tests.load.measure import measuring, restarts

LOCUST = Path(__file__).with_name("locustfile.py")
SETTLE = 20
"""Seconds Locust has to start before the contest does."""


def run(top: Path, people: int, machines: int, drain: int) -> bool:
    """`drain` is how many minutes the machines have for what is left."""
    crowd = crowd_of(top, people)
    contest = contests.make(crowd, crowd.contestants(people))
    folder = folder_of(top, f"people-{people}")
    project = server.project()
    with server.machines(machines), measuring(folder / "measures.csv") as most:
        before = restarts(project)
        start = float(int(time.time()) + SETTLE)
        contest.runs_from(crowd.organiser, start, start + phases.LENGTH)
        contest.save(folder / "contest.json")
        _locust(top / "people.json", folder, people)
        ended = time.time()
        sent = Ledger(folder / "sent.jsonl").read()
        wrong = check(contest, crowd.organiser, sent, drain)
        waited = (time.time() - ended) / 60
        after = restarts(project)
    print(said(sent, wrong))
    print(f"the last result came {waited:.0f} minutes after everyone had left")
    print(*(f"{what}: {value:.0f}" for what, value in sorted(most.items())), sep="\n")
    stopped = [name for name, at in after.items() if before.get(name) != at]
    given_up = [one for one in sent if one.number is None]
    return marks.told(
        [
            *_page_marks(folder / "locust_stats.csv"),
            Mark("submissions lost, doubled or scored wrong", 0, len(wrong)),
            Mark("submissions given up", 0, len(given_up)),
            Mark(f"containers that stopped, {stopped}", 0, len(stopped)),
            Mark(
                "database connections at once",
                marks.CONNECTIONS,
                most.get("connections, all", 0),
            ),
        ]
    )


def _locust(crowd: Path, folder: Path, people: int) -> None:
    length = SETTLE + phases.LENGTH + phases.STAY + 60
    command = [
        *(sys.executable, "-m", "locust", "--locustfile", str(LOCUST)),
        *("--headless", "--only-summary", "--host", stack.APP),
        *("--users", str(people), "--spawn-rate", str(people)),
        *("--run-time", f"{length}s", "--exit-code-on-error", "0"),
        *("--csv", str(folder / "locust"), "--html", str(folder / "locust.html")),
        *("--people", str(crowd), "--run", str(folder)),
    ]
    env = os.environ | {"PYTHONPATH": str(stack.DEPLOY)}
    subprocess.run(command, cwd=stack.DEPLOY, env=env, check=True)


def _page_marks(stats: Path) -> list[Mark]:
    with stats.open() as file:
        found = [each for each in csv.DictReader(file) if each["Type"]]
    failed = sum(int(each["Failure Count"]) for each in found)
    made = [Mark("requests that failed", 0, failed)]

    def add(what: str, each: dict[str, str], column: str, most: float) -> None:
        made.append(Mark(what, most, round(float(each[column]) / 1000, 2), " s"))

    for each in found:
        name = each["Name"]
        if each["Type"] == "PAGE":
            add(f"page {name}, 99 in 100", each, "99%", marks.PAGE_SECONDS)
        elif name.endswith("/leaderboards"):
            add(f"{name}, the longest", each, "Max Response Time", marks.PAGE_SECONDS)
        elif each["Type"] == "POST" and name.endswith("{task}/submissions"):
            add(f"submit {name}, 99 in 100", each, "99%", marks.SUBMIT_SECONDS)
    return made

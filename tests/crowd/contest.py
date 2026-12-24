"""One contest for a crowd. Each program is right on as many of a task's ten
runs as its sender chose, so a score that is lost, mixed up or worked out wrong
shows."""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tests.crowd import server
from tests.crowd.people import Crowd, Member
from tests.e2e import api
from tests.examples import site
from tests.examples.people import Person
from tests.sample_site.contests import dump

RUNS = 10
WORKFLOW = "judgekit/classic@v1"
TASK: dict[str, Any] = {
    "workflow": WORKFLOW,
    "inputs": {
        "code": {"contestant": {"label": "Your solution", "max_size": "600MB"}},
        "language": "python",
        "time_limit": 2,
        "memory_limit": 256,
    },
    "runs": [
        {"input": f"tests/{n}.in", "answer": f"tests/{n}.ans"}
        for n in range(1, RUNS + 1)
    ],
    "scoring": {
        "values": {"score": "sum(all.score)"},
        "show": {
            "always": {
                "values": ["score"],
                "runs": [{"of": "all", "fields": ["verdict"]}],
            }
        },
    },
    "submissions": {"max": 1000, "rate": {"count": 20, "per": 1}},
}
PROGRAM = """\
# {note}
n = int(open("/data/input").read())
print(n * n if n <= {right} else -1)
"""
DAY = 24 * 3600


def program(folder: Path, right: int) -> Path:
    """Squares a number, on the first `right` runs alone. No two are the same
    file, so the site stores each."""
    note = uuid.uuid4().hex
    file = folder / f"{note}.py"
    file.write_text(PROGRAM.format(note=note, right=right))
    return file


@dataclass
class Contest:
    org: str
    name: str
    tasks: list[str]
    contestants: dict[str, str]
    """Each one's id, by username."""
    made: float
    start: float
    end: float

    @property
    def path(self) -> str:
        return f"/orgs/{self.org}/contests/{self.name}"

    def task(self, name: str) -> str:
        return f"{self.path}/tasks/{name}"

    def save(self, file: Path) -> None:
        file.write_text(json.dumps(asdict(self)))

    @classmethod
    def read(cls, file: Path) -> Contest:
        return cls(**json.loads(file.read_text()))

    def runs_from(self, organiser: Person, start: float, end: float) -> None:
        self.start, self.end = start, end
        self._write(organiser, "published")

    def _write(self, organiser: Person, state: str) -> None:
        columns = {f"best_{t}": f"otherwise(max({t}.score), 0)" for t in self.tasks}
        settings = {
            "name": self.name,
            "start": datetime.fromtimestamp(self.start, UTC).strftime(api.WHEN),
            "end": datetime.fromtimestamp(self.end, UTC).strftime(api.WHEN),
            "state": state,
            "visibility": "everyone",
            "registration": {
                "ways": [{"signup": {"name": "Anyone", "approval": "auto"}}]
            },
            "tasks": [{"id": task} for task in self.tasks],
            "leaderboards": {
                "standings": {
                    "title": "Standings",
                    "audience": {"who": "everyone", "rows": "all"},
                    "columns": columns | {"points": " + ".join(columns)},
                    "sort": [{"points": "desc"}],
                    "display": ["points", *columns],
                }
            },
        }
        settings = site.Formulas(organiser.caller).contest(settings)
        file = f"{self.path}/files/contest.yaml"
        token = organiser.caller.get(file)["token"]
        body = {"content": dump(settings), "token": token}
        site.taken(api.send_confirmed(organiser.caller, "PUT", file, body))


def make(crowd: Crowd, contestants: list[Member], tasks: int = 3) -> Contest:
    """Published, open for a day, with everyone in and their places to submit
    made."""
    made = time.time()
    stamp = f"{int(made) % 10**8:08d}"
    organiser = crowd.organiser
    names = [f"part{n}" for n in range(1, tasks + 1)]
    contest = Contest(f"crowd-{stamp}", "rush", names, {}, made, made, made + DAY)
    site.make(organiser.caller, "/orgs", {"name": contest.org})
    contests = f"/orgs/{contest.org}/contests"
    site.send(organiser.caller, "POST", contests, {"name": contest.name})
    for task in names:
        body = {"name": task}
        site.send(organiser.caller, "POST", f"{contest.path}/tasks", body)
    workflow = site.Workflows(organiser.caller, stamp).ensure(WORKFLOW)
    request = site.Formulas(organiser.caller).task(TASK | {"workflow": workflow})
    with tempfile.TemporaryDirectory() as folder:
        files = Path(folder)
        (files / "statement.md").write_text("# Square\n\nPrint a number's square.\n")
        (files / "tests").mkdir()
        for n in range(1, RUNS + 1):
            (files / f"tests/{n}.in").write_text(f"{n}\n")
            (files / f"tests/{n}.ans").write_text(f"{n * n}\n")
        for task in names:
            titled = request | {"name": task}
            saved = site.save_task(organiser.caller, contest.task(task), titled, files)
            assert saved.number is not None, saved.told
            # It opens to no one before a machine has checked it.
            site.wait_checked(organiser.caller, contest.task(task), saved.number)
    contest.runs_from(organiser, made, made + DAY)

    def enter(member: Member) -> str:
        path = f"{contest.path}/contestants"
        return str(site.send(member.person().caller, "POST", path, {})["id"])

    with ThreadPoolExecutor(8) as pool:
        ids = pool.map(enter, contestants)
        contest.contestants = {
            m.username: i for m, i in zip(contestants, ids, strict=True)
        }
    _wait_for_places(contest, len(contestants) * tasks)
    return contest


def _wait_for_places(contest: Contest, wanted: int) -> None:
    """The site makes each contestant's repository for each task in the background."""
    count = (
        "select count(*) as made from repository where lower_name like '%.sub' "
        f"and created_unix >= {int(contest.made)}"
    )
    found, since = 0, time.monotonic()
    while found < wanted:
        time.sleep(5)
        now = server.rows(count, "forgejo")[0]["made"]
        if now > found:
            found, since = now, time.monotonic()
        assert time.monotonic() - since < 180, f"{found} places of {wanted} were made"
    print(f"{found} places to submit in {time.time() - contest.made:.0f} s", flush=True)

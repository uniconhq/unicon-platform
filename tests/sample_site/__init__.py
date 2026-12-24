"""What the development stack is seeded with: five people, two orgs, the
workflows they build on each other's, and three contests, made through the API
as each person would make it, every submission graded by the real grading machine.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from tests.e2e import api
from tests.sample_site import contests

HERE = Path(__file__).resolve().parents[2] / "examples/sample-site"
PEOPLE = ("alice", "bob", "carol", "dan", "erin")
CLUB = "riverside"
KIT = "judgekit"
LANGUAGES = {
    ".c": "c",
    ".cpp": "cpp",
    ".java": "java",
    ".kt": "kotlin",
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".cs": "csharp",
    ".rs": "rust",
    ".R": "r",
    ".rb": "ruby",
}
ON_TIME = "bob"
"""Who sends Spring's late task its first submission, before it is due."""
LATE_BY = timedelta(minutes=1)
"""How long after the due time everyone else's submissions to it are sent."""
GRADINGS_WAIT = timedelta(minutes=30)
GRADINGS_POLL = 5
"""Seconds between looks at the gradings still going."""


@dataclass(frozen=True)
class Workflow:
    """`made` adds files to the draft by an upload before v1."""

    maker: str
    owner: str
    name: str
    versions: tuple[str, ...] = ("v1",)
    made: dict[str, Callable[[], bytes]] = field(default_factory=dict)


def fewest_coins() -> bytes:
    """The fewest of coins 1, 7, 10 and 25 for each amount to 1,000,000,
    two bytes each, little-endian, as riverside/coins' checker reads them."""
    fewest = [0] * 1_000_001
    for amount in range(1, len(fewest)):
        fewest[amount] = 1 + min(
            fewest[amount - coin] for coin in (1, 7, 10, 25) if coin <= amount
        )
    return b"".join(count.to_bytes(2, "little") for count in fewest)


WORKFLOWS = (
    Workflow("dan", KIT, "classic"),
    Workflow("dan", KIT, "interactive"),
    Workflow("dan", KIT, "check"),
    Workflow("dan", KIT, "special"),
    Workflow("dan", KIT, "compare"),
    Workflow("dan", KIT, "harness"),
    Workflow("dan", KIT, "detect"),
    Workflow("alice", "alice", "two-sum"),
    Workflow("alice", CLUB, "standard"),
    Workflow("alice", CLUB, "coins", made={"data/fewest.bin": fewest_coins}),
    Workflow("dan", "dan", "round-trip"),
    Workflow("bob", "bob", "practice"),
)
"""In the order they must be published: a box's version before the
workflow that uses it."""


def seed(callers: dict[str, api.Caller], say: Callable[[str], None]) -> None:
    """Each step as the person who would take it."""
    alice, dan = callers["alice"], callers["dan"]
    say("making the orgs")
    make_orgs(alice, dan)
    say("publishing the workflows")
    for workflow in WORKFLOWS:
        publish(callers[workflow.maker], workflow)
    hold_contests(callers, say)


def hold_contests(callers: dict[str, api.Caller], say: Callable[[str], None]) -> None:
    alice = callers["alice"]
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    spring_start, relay_start = now - timedelta(hours=3), now - timedelta(hours=1)
    spring_end, relay_end = now + timedelta(hours=2), now + timedelta(days=14)
    say("writing the contests and their tasks")
    write(alice, contests.SPRING, contests.spring("draft", spring_start, spring_end))
    write(alice, contests.RELAY, contests.relay("draft", relay_start, relay_end))
    write(alice, contests.AUTUMN, contests.autumn(now + timedelta(days=60)))
    for contest, tasks in (
        (contests.SPRING, contests.SPRING_TASKS),
        (contests.RELAY, contests.RELAY_TASKS),
        (contests.AUTUMN, contests.AUTUMN_WRITTEN),
    ):
        for task in tasks:
            api.save_task(
                alice,
                task_path(contest, task),
                task_request(contest, task),
                task_files(contest, task),
            )
    say("opening Spring Open and Summer Relay once their tasks are published")
    api.open_once_published(
        alice,
        contest_path(contests.SPRING),
        contests.spring("published", spring_start, spring_end),
    )
    api.open_once_published(
        alice,
        contest_path(contests.RELAY),
        contests.relay("published", relay_start, relay_end),
    )
    say("letting the contestants in")
    spring = contest_path(contests.SPRING)
    for who in ("bob", "carol", "erin"):
        register(callers[who], spring)
    relay = contest_path(contests.RELAY)
    register(callers["bob"], relay, "Bob & Carol")
    callers["bob"].send(
        "POST", f"{relay}/contestants/mine/invites", {"username": "carol"}
    )
    for invite in callers["carol"].get("/me/invites"):
        callers["carol"].send("POST", f"/me/invites/{invite['id']}/accept", {})
    erin = register(callers["erin"], relay, "Erin")
    for contest in (spring, relay):
        approve_everyone(alice, contest)
    alice.send(
        "PUT",
        f"{relay}/organise/contestants/{erin}/extension",
        {"seconds": 2 * 86400, "tasks": ["round-trip"]},
    )
    say("asking and answering")
    threads(callers)
    say("submitting")
    programs = submissions()
    on_time = [p for p in programs if p[2] == contests.LATE_TASK and p[0] == ON_TIME]
    late = [p for p in programs if p[2] == contests.LATE_TASK and p[0] != ON_TIME]
    sent = [submit(callers[p[0]], *p[1:]) for p in on_time]
    due = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=1)
    time.sleep(1)
    api.write_contest(
        alice, spring, contests.spring("published", spring_start, spring_end, due)
    )
    sent += [
        submit(callers[p[0]], *p[1:]) for p in programs if p[2] != contests.LATE_TASK
    ]
    say(f"waiting until {contests.LATE_TASK} is a minute past due")
    time.sleep(max(0.0, (due + LATE_BY - datetime.now(UTC)).total_seconds()))
    sent += [submit(callers[p[0]], *p[1:]) for p in late]
    say(f"waiting for {len(sent)} gradings")
    for (who, task, number), grading in zip(
        sent, all_graded(callers, sent), strict=True
    ):
        say(f"  {who} {task.rsplit('/', 1)[1]} #{number}: {grading['status']}")
    say("closing Spring Open and releasing its results")
    closed = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=1)
    time.sleep(1)
    api.write_contest(
        alice, spring, contests.spring("published", spring_start, closed, due)
    )
    for task in contests.SPRING_TASKS:
        alice.send(
            "POST",
            f"{task_path(contests.SPRING, task)}/results/release",
            {"confirm": True},
        )


def all_graded(
    callers: dict[str, api.Caller], sent: list[tuple[str, str, int]]
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + GRADINGS_WAIT.total_seconds()
    found: dict[int, dict[str, Any]] = {}
    while True:
        for index, (who, task, number) in enumerate(sent):
            if index not in found:
                grading = callers[who].get(f"{task}/submissions/{number}")["grading"]
                if grading["status"] not in api.UNFINISHED:
                    found[index] = grading
        if len(found) == len(sent):
            return [found[index] for index in range(len(sent))]
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"{len(sent) - len(found)} of {len(sent)} gradings were not done in "
                f"{GRADINGS_WAIT}"
            )
        time.sleep(GRADINGS_POLL)


NEW_ORG = {"display_name": None, "description": ""}
"""An org's profile as it is made, which the change to it names."""


def make_orgs(alice: api.Caller, dan: api.Caller) -> None:
    alice.send("POST", "/orgs", {"name": CLUB})
    alice.send(
        "PATCH",
        f"/orgs/{CLUB}",
        {
            "display_name": "Riverside Coding Club",
            "description": "Weekly practice and two opens a year.",
            "seen": NEW_ORG,
        },
    )
    dan.send("POST", "/orgs", {"name": KIT})
    dan.send(
        "PATCH",
        f"/orgs/{KIT}",
        {
            "display_name": "Judge Kit",
            "description": "Judging workflows to build on: checkers and judges.",
            "seen": NEW_ORG,
        },
    )
    alice.send("POST", f"/orgs/{CLUB}/roles", {"username": "dan", "role": "manager"})


def publish(maker: api.Caller, workflow: Workflow) -> None:
    path = f"/workflows/{workflow.owner}/{workflow.name}"
    folder = HERE / "workflows" / workflow.owner / workflow.name
    maker.send("POST", "/workflows", {"owner": workflow.owner, "name": workflow.name})
    uploads = {
        name: upload(maker, path, name, make()) for name, make in workflow.made.items()
    }
    for number, version in enumerate(workflow.versions):
        api.save_draft(maker, path, folder / version, uploads if number == 0 else {})
        maker.send("POST", f"{path}/versions", {"version": version})
    if (folder / "draft").is_dir():
        api.save_draft(maker, path, folder / "draft", {})


def upload(maker: api.Caller, path: str, name: str, content: bytes) -> str:
    return api.send_in_parts(maker, f"{path}/part-uploads", name, content)


def write(alice: api.Caller, contest: str, settings: str) -> None:
    alice.send("POST", f"/orgs/{CLUB}/contests", {"name": contest})
    for task in contests_tasks(contest):
        alice.send("POST", f"{contest_path(contest)}/tasks", {"name": task})
    api.write_contest(alice, contest_path(contest), settings)


def contests_tasks(contest: str) -> tuple[str, ...]:
    return {
        contests.SPRING: contests.SPRING_TASKS,
        contests.RELAY: contests.RELAY_TASKS,
        contests.AUTUMN: contests.AUTUMN_TASKS,
    }[contest]


def register(contestant: api.Caller, contest: str, name: str | None = None) -> str:
    """`name` is for contests where contestants are teams."""
    made = contestant.send(
        "POST", f"{contest}/contestants", {"name": name} if name else {}
    )
    return str(made["id"])


def approve_everyone(organiser: api.Caller, contest: str) -> None:
    for row in api.contestant_rows(organiser, contest):
        if row.get("status") == "pending":
            organiser.send(
                "POST", f"{contest}/organise/contestants/{row['id']}/approve", {}
            )


def threads(callers: dict[str, api.Caller]) -> None:
    spring, relay = contest_path(contests.SPRING), contest_path(contests.RELAY)
    asked = callers["bob"].send(
        "POST",
        f"{spring}/questions",
        {
            "title": "Diagonal land",
            "body": "Are two land cells that touch only at a corner the same island?",
            "task": "islands",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    callers["alice"].send(
        "POST",
        f"{spring}/organise/questions/{asked['asker']}/{asked['number']}/announcement",
        {
            "title": "Grid Islands: corners do not join",
            "body": "Cells that touch only at a corner are separate islands.",
        },
    )
    callers["alice"].send(
        "POST",
        f"{spring}/announcements",
        {
            "title": "Results after the close",
            "body": "Grid Islands' points are shown once we release the results.",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    callers["erin"].send(
        "POST",
        f"{relay}/questions",
        {
            "title": "Same number twice?",
            "body": "If k is 10 and 5 appears once, may I print its place twice?",
            "task": "pairs",
            "idempotency_key": uuid.uuid4().hex,
        },
    )


def submissions() -> list[tuple[str, str, str, Path]]:
    """In each contest and task, everyone's first before anyone's second."""
    found: list[tuple[str, str, str, Path]] = []
    for contest in sorted((HERE / "programs").iterdir()):
        for task in sorted(contest.iterdir()):
            programs = sorted(task.iterdir(), key=lambda p: (attempt(p), p.name))
            found += [
                (p.stem.rsplit("-", 1)[0], contest.name, task.name, p) for p in programs
            ]
    return found


def attempt(program: Path) -> int:
    return int(program.stem.rsplit("-", 1)[1])


def submit(
    contestant: api.Caller, contest: str, task: str, program: Path
) -> tuple[str, str, int]:
    who = program.stem.rsplit("-", 1)[0]
    path = task_path(contest, task)
    number = api.submit(
        contestant,
        path,
        program.name,
        program.read_bytes(),
        values={"language": LANGUAGES[program.suffix]},
    )
    return who, path, number


def task_files(contest: str, task: str) -> dict[str, str]:
    return {
        name: file.read_text(encoding="utf-8")
        for name, file in api.files_of(task_folder(contest, task)).items()
        if name != api.REQUEST_FILE
    }


def task_request(contest: str, task: str) -> str:
    return (task_folder(contest, task) / api.REQUEST_FILE).read_text(encoding="utf-8")


def task_folder(contest: str, task: str) -> Path:
    return HERE / "contests" / contest / "tasks" / task


def contest_path(contest: str) -> str:
    return f"/orgs/{CLUB}/contests/{contest}"


def task_path(contest: str, task: str) -> str:
    return f"{contest_path(contest)}/tasks/{task}"

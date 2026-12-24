"""Checks that a site keeps what it holds through a backup, a restart of the
server and a restore onto an empty one.

    UNICON_E2E_URL=http://localhost:8080 uv run scripts/keep-site.py FOLDER fill
    ... keep-site.py FOLDER back-up
    ... keep-site.py FOLDER check
    ... keep-site.py FOLDER check --restored

`fill` has 20 people play one contest, and writes down all they read of it. Then
`back-up` has them submit to another and, while the first of it is graded, starts
the timer's own backup (`deploy/scripts/install-timers.py`); they submit once more as it
ends, which a restored site must not have. `check` compares. FOLDER keeps the
people, so take it along to a new server. Only for a site made for this.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("UNICON_E2E_URL", "http://localhost:8080")

from tests.breaking.cases import as_one_is
from tests.crowd import contest as contests
from tests.crowd import kept, server
from tests.crowd.contest import Contest
from tests.crowd.ledger import Ledger, Sent, check, hand_in, skipped
from tests.crowd.people import Crowd, Member
from tests.e2e.standard import Machine

CONTESTANTS = 20
GRADED_WITHIN = 30
"""Minutes, some of which Forgejo needs to give up a grading that was cut off."""


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("does", choices=["fill", "back-up", "check"])
    parser.add_argument("--restored", action="store_true")
    parser.add_argument(
        "--machines", type=int, default=0, help="Standard ones to start and leave"
    )
    asked = parser.parse_args()
    for _ in range(asked.machines):
        Machine().set_up()
    run = Run(asked.folder.resolve())
    match asked.does:
        case "fill":
            wrong = run.fill()
        case "back-up":
            wrong = run.back_up()
        case _:
            wrong = run.check(restored=asked.restored)
    print(*wrong, f"{len(wrong)} wrong", sep="\n")
    sys.exit(bool(wrong))


class Run:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.crowd = Crowd(folder / "people.json")
        self.played, self.cut = folder / "played.json", folder / "cut.json"
        self.reads = folder / "reads.json"
        self.before = Ledger(folder / "before-the-backup.jsonl")
        self.after = Ledger(folder / "after-the-backup.jsonl")

    def fill(self) -> list[str]:
        self.crowd.grow(CONTESTANTS)
        contestants = self.crowd.contestants(CONTESTANTS)
        contest = contests.make(self.crowd, contestants, tasks=2)
        sent = [
            each
            for task in contest.tasks
            for each in _all_send(contest, task, contestants)
        ]
        wrong = check(contest, self.crowd.organiser, sent, GRADED_WITHIN)
        contest.save(self.played)
        self.reads.write_text(json.dumps(kept.reads(contest, self.crowd)))
        return wrong

    def back_up(self) -> list[str]:
        assert not self.cut.exists(), f"{self.folder} has had its backup: fill another"
        contestants = self.crowd.contestants(CONTESTANTS)
        contest = contests.make(self.crowd, contestants, tasks=1)
        contest.save(self.cut)
        _keep(self.before, _all_send(contest, contest.tasks[0], contestants))
        as_one_is("running", within=0)()
        server.run("sudo", "systemctl", "start", "unicon-backup.service")
        said = ("journalctl", "--unit=unicon-backup", "--lines=10", "--output=cat")
        print(server.run("sudo", *said))
        _keep(self.after, _all_send(contest, contest.tasks[0], contestants))
        return []

    def check(self, *, restored: bool) -> list[str]:
        """The contest played before the backup reads as it did, and in the other
        each is graded once and right, whatever cut its grading off."""
        played, cut = Contest.read(self.played), Contest.read(self.cut)
        now = json.loads(json.dumps(kept.reads(played, self.crowd)))
        wrong = kept.changed(json.loads(self.reads.read_text()), now)
        sent = self.before.read() + ([] if restored else self.after.read())
        wrong += check(cut, self.crowd.organiser, sent, GRADED_WITHIN) + skipped(sent)
        # An account can still be made, and its owner signs in.
        self.crowd.grow(len(self.crowd.members))
        return wrong


def _all_send(contest: Contest, task: str, contestants: list[Member]) -> list[Sent]:
    def send(member: Member) -> Sent:
        return hand_in(member.person(), contest, task, random.randint(0, contests.RUNS))

    with ThreadPoolExecutor(len(contestants)) as pool:
        return list(pool.map(send, contestants))


def _keep(ledger: Ledger, sent: list[Sent]) -> None:
    for one in sent:
        ledger.add(one)


if __name__ == "__main__":
    main()

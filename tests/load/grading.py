"""How fast machines grade, on the starter workflow and a program that takes no
time: a result on a quiet site, then how many a minute with work always waiting."""

from __future__ import annotations

import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.crowd import contest as contests
from tests.crowd import server
from tests.crowd.contest import Contest
from tests.crowd.ledger import Ledger, check, hand_in, said
from tests.crowd.people import Member
from tests.load import marks
from tests.load.common import crowd_of, folder_of
from tests.load.marks import Mark

FOR_EACH_MACHINE = 20
ALONE = 5


def run(top: Path, machines: int) -> bool:
    machines_now = max(machines, 1)
    crowd = crowd_of(top, FOR_EACH_MACHINE * machines_now)
    contestants = crowd.contestants(FOR_EACH_MACHINE * machines_now)
    contest = contests.make(crowd, contestants, tasks=1)
    folder = folder_of(top, f"grading-{machines}-machines")
    ledger = Ledger(folder / "sent.jsonl")

    def send(member: Member) -> None:
        person = member.person()
        ledger.add(hand_in(person, contest, contest.tasks[0], contests.RUNS))

    with server.machines(machines), ThreadPoolExecutor(len(contestants)) as pool:
        # Each machine sets up Python for its first, so these are not counted.
        list(pool.map(send, contestants[: 2 * machines_now]))
        _wait_quiet(contest)
        alone = []
        for member in contestants[:ALONE]:
            began = time.monotonic()
            send(member)
            _wait_quiet(contest)
            alone.append(time.monotonic() - began)
        together = time.time()
        list(pool.map(send, contestants))
        _wait_quiet(contest)
        wrong = check(contest, crowd.organiser, ledger.read(), 1)
    # From when they were sent: the first steps of all of them end before the first
    # result.
    ended = [each["at"] for each in server.rows(_ended_since(contest, together))]
    a_minute = 60 * len(ended) / (ended[-1] - together)
    print(said(ledger.read(), wrong))
    print(f"alone: {', '.join(f'{each:.1f}' for each in alone)} s to a result")
    print(f"together: {a_minute:.1f} results a minute, over {len(ended)} gradings")
    median = round(statistics.median(alone), 1)
    return marks.told(
        [
            Mark("submissions lost, doubled or scored wrong", 0, len(wrong)),
            Mark("a result on a quiet site", marks.QUIET_SECONDS, median, " s"),
        ]
    )


def _of(contest: Contest) -> str:
    contestants = server.one_of([*contest.contestants.values()])
    return (
        "split_part(g.task_id, '/', 1) || '/' || split_part(g.task_id, '/', 2) in "
        f"(select contest_id from contestants where id in {contestants})"
    )


def _wait_quiet(contest: Contest) -> None:
    waiting = ["queued", "dispatched", "running"]
    asked = (
        f"select 1 as one from gradings g where {_of(contest)} "
        f"and status in {server.one_of(waiting)}"
    )
    while server.rows(asked):
        time.sleep(0.2)


def _ended_since(contest: Contest, since: float) -> str:
    return (
        "select extract(epoch from finished_at)::float as at from gradings g "
        f"where {_of(contest)} and queued_at >= to_timestamp({since}) "
        "and status = 'done' and pipeline = 'grading' order by finished_at"
    )

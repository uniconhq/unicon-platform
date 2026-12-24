"""What each contestant was told of what they sent, and what the site then
holds: a fast site that lost one, or graded it twice, has failed."""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from tests.crowd import contest as contests
from tests.crowd import server
from tests.crowd.contest import Contest
from tests.examples import compare, site
from tests.examples.people import Person
from tests.examples.play import cells_of

NO_ANSWER = (AssertionError, ConnectionError, httpx.HTTPError)
CLOCKS_APART = 2.0
"""Seconds this computer's clock and the site's may differ."""


@dataclass
class Sent:
    username: str
    task: str
    key: str
    right: int
    """On how many runs it is right, which is its score."""
    first_sent: float
    answered: float = 0.0
    number: int | None = None
    """What the site said it was taken as; none when it never said so."""
    failures: list[str] = field(default_factory=list)
    """What each try before that was told."""


@dataclass
class Held:
    """A submission as the site's database has it."""

    key: str
    number: int
    at: float
    done: int
    failed: int
    unfinished: int
    score: str | None = None


def hand_in(
    person: Person,
    contest: Contest,
    task: str,
    right: int,
    *,
    tries: int = 3,
    apart: float = 5,
) -> Sent:
    """Sends one program as the site's page does: again with the same key when no
    answer came or the site was busy, as a person who presses Submit again."""
    sent = Sent(person.username, task, uuid.uuid4().hex, right, time.time())
    path = contest.task(task)
    inputs: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as folder:
        file = contests.program(Path(folder), right)
        for number in range(tries):
            time.sleep(apart if number else 0)
            try:
                inputs = inputs or site.uploaded(person, path, {"code": file})
                body = {"idempotency_key": sent.key, "inputs": inputs}
                made = site.send(person.caller, "POST", f"{path}/submissions", body)
                sent.number = made["number"]
            except site.Refused as refused:
                sent.failures.append(str(refused))
                if refused.status < 500 and refused.status != 429:
                    break
            except NO_ANSWER as failed:
                sent.failures.append(f"{type(failed).__name__}: {str(failed)[:300]}")
            sent.answered = time.time()
            if sent.number is not None:
                break
    return sent


class Ledger:
    """Kept on disk, a line for each, so a run cut short can still be checked."""

    def __init__(self, file: Path) -> None:
        self._file = file

    def add(self, sent: Sent) -> None:
        with self._file.open("a") as ledger:
            ledger.write(json.dumps(asdict(sent)) + "\n")

    def read(self) -> list[Sent]:
        if not self._file.exists():
            return []
        return [Sent(**each) for each in server.lines_of(self._file.read_text())]


def held(contest: Contest) -> list[Held]:
    """Every submission to the contest, whoever was told of it."""
    counts = ", ".join(
        f"count(g.id) filter (where g.status in {server.one_of(statuses)}) as {name}"
        for name, statuses in {
            "done": ["done"],
            "failed": ["system_error", "cancelled", "over_limit"],
            "unfinished": ["queued", "dispatched", "running"],
        }.items()
    )
    found = server.rows(
        "select s.idempotency_key as key, s.number, "
        f"extract(epoch from s.submitted_at)::float as at, {counts} "
        "from submissions s left join gradings g on g.submission_id = s.id "
        "where split_part(s.workspace_id, '/@', 1) in "
        "(select contest_id from contestants "
        f"where id in {server.one_of([*contest.contestants.values()])}) group by s.id"
    )
    return [Held(**each) for each in found]


def wait_graded(contest: Contest, minutes: float) -> list[Held]:
    """What it holds once nothing waits to be graded, or after `minutes`. One that
    failed and is not being tried again waits for a manager, not for us."""
    deadline = time.monotonic() + minutes * 60
    while True:
        found = held(contest)
        waiting = [e for e in found if e.unfinished or not (e.done or e.failed)]
        if not waiting or time.monotonic() > deadline:
            return found
        time.sleep(5)


def differences(sent: Iterable[Sent], kept: Iterable[Held]) -> list[str]:
    """What the site lost, made twice, graded other than once, or scored wrong."""
    wrong: list[str] = []
    by_key: dict[str, list[Held]] = defaultdict(list)
    for each in kept:
        by_key[each.key].append(each)
    for one in sent:
        where = f"{one.username}, {one.task} {one.number}"
        found = by_key.pop(one.key, [])
        if one.number is None and not found:
            continue
        if not found:
            wrong.append(f"{where}: LOST, taken and not there")
            continue
        if len(found) > 1:
            wrong.append(f"{where}: made {len(found)} times")
        mine = found[0]
        if one.number not in (None, mine.number):
            wrong.append(f"{where}: is kept as number {mine.number}")
        if not one.first_sent - CLOCKS_APART < mine.at < one.answered + CLOCKS_APART:
            off = mine.at - one.first_sent
            wrong.append(f"{where}: its time is {off:.0f} s after it was first sent")
        if mine.unfinished or mine.done != 1:
            wrong.append(
                f"{where}: {mine.done} results, {mine.failed} failed attempts, "
                f"{mine.unfinished} unfinished"
            )
        elif not compare.same(one.right, mine.score):
            wrong.append(f"{where}: scored {mine.score}, not {one.right}")
    wrong += [f"key {key}: there, and nobody sent it" for key in by_key]
    return wrong


def check(
    contest: Contest, organiser: Person, sent: list[Sent], minutes: float
) -> list[str]:
    """`differences` with each score as organisers read it, and the leaderboard
    beside the scores it must add up to."""
    kept = wait_graded(contest, minutes)
    by_key = {one.key: one for one in sent}

    def read_score(mine: Held) -> None:
        one = by_key.get(mine.key)
        if one is None or mine.unfinished or not mine.done:
            return
        contestant = contest.contestants[one.username]
        path = contest.task(one.task)
        got = site.graded(organiser.caller, path, contestant, mine.number, set())
        scores = {each["name"]: each["number"] for each in got["run_values"]}
        mine.score = scores["score"]

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(read_score, kept))
    wrong = differences(sent, kept)
    shown = organiser.caller.get(f"{contest.path}/leaderboards/standings")["rows"]
    points = {row["contestant"]["id"]: cells_of(row)["points"] for row in shown}
    counted = [by_key[each.key] for each in kept if each.key in by_key]
    return wrong + points_differ(counted, contest.contestants, points)


def points_differ(
    counted: Iterable[Sent], contestants: Mapping[str, str], points: Mapping[str, Any]
) -> list[str]:
    best: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for one in counted:
        mine = best[one.username]
        mine[one.task] = max(mine[one.task], one.right)
    return [
        f"{username} has {points.get(contestants[username])} points, not {right}"
        for username, right in ((name, sum(b.values())) for name, b in best.items())
        if not compare.same(right, points.get(contestants[username]))
    ]


def skipped(sent: Iterable[Sent]) -> list[str]:
    """A number nobody was given: a submit that failed used up an attempt."""
    numbers: dict[tuple[str, str], list[int]] = defaultdict(list)
    for one in sent:
        numbers[one.username, one.task].append(one.number or 0)
    return [
        f"{username}, {task}: numbered {sorted(found)}"
        for (username, task), found in numbers.items()
        if sorted(found) != list(range(1, len(found) + 1))
    ]


def said(sent: list[Sent], wrong: list[str]) -> str:
    taken = [one for one in sent if one.number is not None]
    again = [one for one in taken if one.failures]
    waits = sorted(one.answered - one.first_sent for one in taken)
    longest = (
        f", the longest {waits[-1]:.0f} s after it was first sent" if waits else ""
    )
    told = [
        f"{len(sent)} sent, {len(taken)} taken{longest}, {len(again)} of them again"
    ]
    told += [f"{o.username} gave up: {o.failures}" for o in sent if o.number is None]
    return "\n".join([*told, *wrong, "WRONG" if wrong else "nothing lost or wrong"])

"""One case, as often as asked: everyone submits, something breaks and is put
back, and what the site holds is compared with what each was told."""

from __future__ import annotations

import random
import subprocess
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from tests.breaking.cases import CASES, SPREAD, Broken, Case
from tests.crowd import contest as contests
from tests.crowd import server
from tests.crowd.contest import Contest
from tests.crowd.ledger import Ledger, Sent, check, hand_in, skipped
from tests.crowd.people import Crowd, Member, Once
from tests.e2e.stack import DEPLOY
from tests.e2e.standard import Machine

CONTESTANTS = 20
GRADED_WITHIN = 15
"""Minutes from when the part is back, or from the machine's death."""
TRIES, APART = 150, 5
"""A contestant sends it again every few seconds, for as long as it takes."""
BACK_WITHIN = 300
CHECK_SITE = DEPLOY / "scripts/check-site.py"
SEEN_AFTER = 90
"""Seconds in which `CHECK_SITE` must name it. Forgejo takes one minute to call a
machine offline."""


def run(folder: Path, names: list[str], times: int, machines: int) -> bool:
    assert CHECK_SITE.exists(), f"there is no {CHECK_SITE} to ask what is broken"
    crowd = Crowd(folder / "people.json")
    crowd.grow(CONTESTANTS)
    contestants = crowd.contestants(CONTESTANTS)
    failed = dict.fromkeys(names, 0)
    with server.machines(machines) as made:
        for name in names:
            contest = contests.make(crowd, contestants, tasks=1)
            ledger = Ledger(folder / f"{contest.org}-{name}.jsonl")
            for each in range(times):
                print(f"\n{name}, {each + 1} of {times}: {CASES[name].what}")
                wrong = _once(CASES[name], contest, crowd, made, ledger)
                told = [f"  FAILS: {one}" for one in wrong] or ["  passes"]
                print(*told, sep="\n", flush=True)
                failed[name] += bool(wrong)
    print("", *(f"{n}: failed {f} of {times}" for n, f in failed.items()), sep="\n")
    return not any(failed.values())


def _once(
    case: Case, contest: Contest, crowd: Crowd, machines: list[Machine], ledger: Ledger
) -> list[str]:
    names = [*server.compose("ps", "--quiet").split(), *(m.name for m in machines)]
    broken = Broken(lambda: None)
    graded: list[str] = []
    with ThreadPoolExecutor(CONTESTANTS) as pool:
        try:
            if case.when is None:
                broken = case.how(machines)
            began = time.monotonic()
            sending = [
                pool.submit(_submit, member, contest)
                for member in crowd.contestants(CONTESTANTS)
            ]
            if case.when is not None:
                case.when()
                broken = case.how(machines)
                began = time.monotonic()
            unseen = _not_seen(broken.said, case.seconds)
            if case.seconds is None:
                graded = _graded(contest, crowd, ledger, sending)
            else:
                time.sleep(max(0, began + case.seconds - time.monotonic()))
        finally:
            broken.put_back()
        _wait_healthy(names)
        if case.seconds is not None:
            graded = _graded(contest, crowd, ledger, sending)
    return unseen + graded


def _submit(member: Member, contest: Contest) -> Sent:
    time.sleep(random.uniform(0, SPREAD))
    right = random.randint(0, contests.RUNS)
    person, task = member.person(Once(member.cookies)), contest.tasks[0]
    return hand_in(person, contest, task, right, tries=TRIES, apart=APART)


def _graded(
    contest: Contest, crowd: Crowd, ledger: Ledger, sending: list[Future[Sent]]
) -> list[str]:
    """What is wrong once all are in and graded, with what this case's
    contestants were told when a submit failed."""
    now = [each.result() for each in sending]
    for one in now:
        ledger.add(one)
    told = {failure for one in now for failure in one.failures}
    for each in sorted(told):
        print(f"  a contestant was told: {each[:200]}")
    since = time.monotonic()
    sent = ledger.read()
    wrong = check(contest, crowd.organiser, sent, GRADED_WITHIN)
    print(f"  the last result came {time.monotonic() - since:.0f} s after that")
    given_up = [f"{one.username} could never submit" for one in now if not one.number]
    return given_up + wrong + skipped(sent)


def _not_seen(said: str, seconds: float | None) -> list[str]:
    """Whether the command for an operator names the problem while it lasts."""
    if not said:
        return []
    deadline = time.monotonic() + min(seconds or SEEN_AFTER, SEEN_AFTER)
    while time.monotonic() < deadline:
        asked = [sys.executable, str(CHECK_SITE)]
        done = subprocess.run(asked, cwd=DEPLOY, capture_output=True, text=True)
        if said in done.stdout:
            return []
        time.sleep(5)
    return [f"check-site.py never said {said!r}"]


def _wait_healthy(names: list[str]) -> None:
    form = (
        "{{.Name}} {{.State.Status}} "
        "{{with .State.Health}}{{.Status}}{{else}}healthy{{end}}"
    )
    deadline = time.monotonic() + BACK_WITHIN
    while True:
        states = server.run("docker", "inspect", "--format", form, *names).splitlines()
        down = [each for each in states if not each.endswith(" running healthy")]
        if not down:
            return
        assert time.monotonic() < deadline, f"did not come back: {', '.join(down)}"
        time.sleep(2)

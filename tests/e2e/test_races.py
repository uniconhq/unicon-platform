"""Two people at once, and people who come and go, in one running contest. Each
race is run `UNICON_E2E_RACES` times, since one that passes once proves little."""

from __future__ import annotations

import copy
import os
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest

from tests.e2e import api
from tests.e2e.access.world import publish_task, publish_workflow
from tests.e2e.stack import needs_stack
from tests.examples import site
from tests.examples.people import People, Person
from tests.sample_site.contests import dump

pytestmark = [needs_stack]

TIMES = range(int(os.environ.get("UNICON_E2E_RACES", "3")))
HOUR = timedelta(hours=1)
LIVE_SECONDS = 120
FRESH = ("alone", "leaver", "newcomer", "removed")
"""Those only one test uses up, beside Bob, his teammate and Dan."""
TASK = """
name: Papers
workflow: ""
inputs:
  paper: {contestant: {label: Your paper}}
  guide: input.txt
runs: [{input: input.txt}]
scoring:
  values: {points: 1000 * min(all.score)}
  show: {always: {values: [points]}}
submissions: {max: 1000, rate: {count: 100, per: 1}}
"""


def at_once(*acts: Callable[[], Any]) -> list[Any]:
    """What each gives, or the refusal it got, all let go together."""
    barrier = Barrier(len(acts))

    def act(each: Callable[[], Any]) -> Any:
        barrier.wait()
        try:
            return each()
        except site.Refused as refused:
            return refused

    with ThreadPoolExecutor(len(acts)) as pool:
        return list(pool.map(act, acts))


class Contest:
    """One that has begun, whose teams change until they first submit."""

    def __init__(self, folder: Path) -> None:
        people = People({"": len(FRESH) + 3})
        names = ("bob", "teammate", "dan", *FRESH)
        self.people = dict(zip(names, people.of(""), strict=True))
        self.alice = people.organiser
        self._paper = folder / "paper.txt"
        self._paper.write_text("0.5\n")
        org = f"races-{people.stamp}"
        self.path = f"/orgs/{org}/contests/races"
        site.send(self.alice.caller, "POST", "/orgs", {"name": org})
        site.send(self.alice.caller, "POST", f"/orgs/{org}/contests", {"name": "races"})
        dan = {"username": self.people["dan"].username, "role": "admin"}
        self.organise("POST", "/roles", dan)
        self._request = api.request_of(TASK)
        self._request["workflow"] = publish_workflow(self.alice.caller, org)
        self._folder = folder / "task"
        self._folder.mkdir()
        (self._folder / "statement.md").write_text("Hand in a paper.\n")
        (self._folder / "input.txt").write_text("nothing\n")
        self._start = datetime.now(UTC) - timedelta(minutes=1)
        self.tasks: list[dict[str, Any]] = []
        self.task("limited", 1)
        self.task("open")
        self.write()

    def organise(self, method: str, path: str, body: object = None) -> Any:
        return site.send(self.alice.caller, method, self.path + path, body)

    def task(self, name: str, most: int | None = None) -> None:
        self.organise("POST", "/tasks", {"name": name})
        path = f"{self.path}/tasks/{name}"
        request = copy.deepcopy(self._request)
        if most is not None:
            request["submissions"]["max"] = most
        publish_task(self.alice.caller, path, request, self._folder)
        self.tasks.append({"id": name})

    def allow(self, task: str, most: int) -> None:
        """That many submissions of each contestant, once contestants are told
        so."""
        path = f"{self.path}/tasks/{task}"
        request = self.alice.caller.get(f"{path}/request")["request"]
        request["submissions"]["max"] = most
        site.taken(api.send_save(self.alice.caller, path, request, []))
        bob = self.people["bob"].caller
        deadline = time.monotonic() + LIVE_SECONDS
        while bob.get(f"{path}/page")["submissions"]["max"] != most:
            assert time.monotonic() < deadline, f"{task} still allows fewer"
            time.sleep(0.2)

    def write_statement(self, organiser: Person, text: str, token: str) -> None:
        """Over the one whose `token` they read."""
        change = {"path": "statement.md", "content": text, "token": token}
        body = {"changes": [change], "message": "Statement", "confirm": True}
        save = f"{self.path}/tasks/open/save"
        site.send(organiser.caller, "POST", save, body)

    def write(self, **changed: datetime) -> None:
        """The settings, with `changed` for the open task's times."""
        points = "otherwise(first(open).points, 0)"
        settings = {
            "name": "Races",
            "start": self._start.strftime(api.WHEN),
            "end": (self._start + 24 * HOUR).strftime(api.WHEN),
            "state": "published",
            "visibility": "signed-in",
            "registration": {"ways": [{"signup": {"approval": "auto"}}]},
            "contestants": {"most": 3, "locks": "first_submission"},
            "leaderboards": {
                "all": {
                    "audience": {"who": "everyone"},
                    "columns": {"points": points},
                    "sort": [{"points": "desc"}],
                    "display": ["points"],
                }
            },
            "tasks": [
                each
                | (
                    {name: at.strftime(api.WHEN) for name, at in changed.items()}
                    if each["id"] == "open"
                    else {}
                )
                for each in self.tasks
            ],
        }
        path = f"{self.path}/files/contest.yaml"
        body = {
            "content": dump(site.Formulas(self.alice.caller).contest(settings)),
            "token": self.alice.caller.get(path)["token"],
        }
        site.taken(api.send_confirmed(self.alice.caller, "PUT", path, body))

    def enter(self, name: str) -> str:
        contestants = f"{self.path}/contestants"
        body = {"name": f"The team of {name}"}
        person = self.people[name].caller
        return str(site.send(person, "POST", contestants, body)["id"])

    def join(self, name: str, host: str) -> None:
        """By an invite of somebody in the team."""
        person = self.people[name]
        invites = f"{self.path}/contestants/mine/invites"
        invited = {"username": person.username}
        site.send(self.people[host].caller, "POST", invites, invited)
        [invite] = person.caller.get("/me/invites")
        site.send(person.caller, "POST", f"/me/invites/{invite['id']}/accept", {})

    def paper(self, name: str, task: str) -> dict[str, Any]:
        """One they have uploaded and not handed in."""
        path = f"{self.path}/tasks/{task}"
        return site.uploaded(self.people[name], path, {"paper": self._paper})

    def submit(
        self, name: str, task: str, inputs: dict[str, Any], key: str | None = None
    ) -> int:
        body = {"idempotency_key": key or uuid.uuid4().hex, "inputs": inputs}
        path = f"{self.path}/tasks/{task}/submissions"
        caller = self.people[name].caller
        return int(site.send(caller, "POST", path, body)["number"])

    def hand_in(self, name: str, task: str = "open") -> int:
        return self.submit(name, task, self.paper(name, task))

    def numbers(self, name: str, task: str) -> list[int]:
        """Those the site holds, as whoever handed them in reads them."""
        path = f"{self.path}/tasks/{task}/submissions"
        return sorted(each["number"] for each in self.people[name].caller.get(path))

    def on_leaderboard(self, contestant: str) -> dict[str, Any] | None:
        rows = self.alice.caller.get(f"{self.path}/leaderboards/all")["rows"]
        return next(
            (row for row in rows if row["contestant"]["id"] == contestant), None
        )


@pytest.fixture(scope="module")
def contest(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Contest]:
    made = Contest(tmp_path_factory.mktemp("races"))
    made.enter("bob")
    made.join("teammate", "bob")
    yield made


def test_two_saves_of_one_task_lose_nobodys_work(contest: Contest) -> None:
    alice, dan = contest.alice, contest.people["dan"]
    statement = f"{contest.path}/tasks/open/files/statement.md"
    for n in TIMES:
        token = alice.caller.get(statement)["token"]
        texts = [f"Hand in a paper, says {who} {n}.\n" for who in ("Alice", "Dan")]

        told = at_once(
            partial(contest.write_statement, alice, texts[0], token),
            partial(contest.write_statement, dan, texts[1], token),
        )

        [kept] = [each for each in (0, 1) if not isinstance(told[each], site.Refused)]
        assert told[1 - kept].status == 409, told
        assert alice.caller.get(statement)["content"] == texts[kept]


def test_of_two_teammates_with_one_attempt_left_one_is_told_why_not(
    contest: Contest,
) -> None:
    for n in TIMES:
        bobs = contest.paper("bob", "limited")
        teammates = contest.paper("teammate", "limited")

        told = at_once(
            partial(contest.submit, "bob", "limited", bobs),
            partial(contest.submit, "teammate", "limited", teammates),
        )

        [refused] = [each for each in told if isinstance(each, site.Refused)]
        assert refused.code == "submission_limit", told
        assert contest.numbers("bob", "limited") == list(range(1, n + 2))
        contest.allow("limited", n + 2)


def test_a_double_submit_is_one_submission(contest: Contest) -> None:
    before = len(contest.numbers("bob", "open"))
    for n in TIMES:
        inputs, key = contest.paper("bob", "open"), uuid.uuid4().hex
        submit = partial(contest.submit, "bob", "open", inputs, key)

        first, second = at_once(submit, submit)

        assert first == second
        assert len(contest.numbers("bob", "open")) == before + n + 1


def test_a_submission_as_the_task_closes_is_kept(contest: Contest) -> None:
    """Its files were asked for before the close, so it is taken on either side
    of it. A task closes no earlier than a submission it has taken, so where the
    submission is first it is the close that is refused."""
    for _ in TIMES:
        before = contest.numbers("bob", "open")
        inputs = contest.paper("bob", "open")
        time.sleep(1)  # The settings' times are whole seconds.

        told, closed = at_once(
            partial(contest.submit, "bob", "open", inputs),
            partial(contest.write, closes=datetime.now(UTC)),
        )

        assert contest.numbers("bob", "open") == [*before, told], told
        if closed is None:
            with pytest.raises(site.Refused):
                contest.submit("bob", "open", contest.paper("bob", "open"))
        else:
            assert closed.status == 422, closed
        contest.write()


def test_whoever_joins_a_team_sees_its_work(contest: Contest) -> None:
    contest.enter("alone")
    contest.join("newcomer", "alone")
    contest.join("leaver", "alone")
    leave = f"{contest.path}/contestants/mine/leave"
    site.send(contest.people["leaver"].caller, "POST", leave, None)

    number = contest.hand_in("alone")

    assert contest.numbers("newcomer", "open") == [number]
    assert contest.numbers("leaver", "open") == []


def test_somebody_removed_submits_no_more_and_leaves_the_leaderboard(
    contest: Contest,
) -> None:
    contestant = contest.enter("removed")
    first = contest.hand_in("removed")
    inputs = contest.paper("removed", "open")
    remove = f"/organise/contestants/{contestant}/remove"

    told, _ = at_once(
        partial(contest.submit, "removed", "open", inputs),
        partial(contest.organise, "POST", remove),
    )

    with pytest.raises(site.Refused) as refused:
        contest.submit("removed", "open", inputs)
    assert refused.value.status == 403
    assert contest.on_leaderboard(contestant) is None
    kept = f"{contest.path}/gradings?contestant={contestant}"
    made = {first} if isinstance(told, site.Refused) else {first, told}
    listed = contest.alice.caller.get(kept)
    assert {row["grading"]["submission_number"] for row in listed} == made


@pytest.mark.parametrize(
    ("name", "method", "path"),
    [("deactivated", "POST", "/me/deactivate"), ("deleted", "DELETE", "/me")],
)
def test_an_account_that_ends_leaves_its_work_and_its_place(
    contest: Contest, name: str, method: str, path: str
) -> None:
    # An account changes only soon after a sign-in, and the races before took longer.
    [contest.people[name]] = People({"": 1}).of("")
    contestant = contest.enter(name)
    number = contest.hand_in(name)
    task = f"{contest.path}/tasks/open"
    site.graded(contest.alice.caller, task, contestant, number, set())
    before = contest.on_leaderboard(contestant)

    site.send(contest.people[name].caller, method, path, None)

    time.sleep(1)
    after = contest.on_leaderboard(contestant)
    assert before is not None
    assert Decimal(before["cells"][0]["number"]) == 500
    assert after is not None
    assert after["cells"] == before["cells"]
    page = f"{task}/organise/submissions/{number}?contestant={contestant}"
    assert contest.alice.caller.get(page)["grading"]["status"] == "done"

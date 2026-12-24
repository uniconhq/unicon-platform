"""Plays one contest on the site by its timeline, on a clock `speed` times
faster than its own, and compares all the site then shows with what is
expected."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from typing import Any

from tests.e2e import api
from tests.e2e.standard import ONLINE_SECONDS, Machine
from tests.examples import compare, read, site
from tests.examples.people import People, Person
from tests.examples.read import Contest
from tests.sample_site.contests import dump

DAY = 24 * 3600
UPLOADS_BEFORE = 10
"""Real seconds before a submission is due that its files start going up, so
that the submit itself is on time."""
WORDS = {
    "closed": "closed",
    "no submissions left": "submissions this task allows",
    "too soon": "submit again",
    "not open yet": "no such task",
}
"""What the site says for each reason a submission is refused."""


@dataclass
class Played:
    name: str
    submissions: int = 0
    refused: int = 0
    looks: int = 0
    wrong: list[str] = field(default_factory=list)
    unsettled: list[str] = field(default_factory=list)
    """The looks the gradings were not ready for: too few machines, which says
    nothing about the scores."""
    waited: float = 0
    """The longest a look waited for its gradings, in seconds."""


@dataclass(frozen=True)
class Playing:
    """A contestant on the site."""

    id: str
    members: list[Person]


class Site:
    def __init__(self, people: People) -> None:
        self.people = people
        self.organiser = people.organiser.caller
        self.workflows = site.Workflows(self.organiser, people.stamp)

    @contextmanager
    def machine(self, org: str) -> Iterator[None]:
        """A Standard machine of the org's own, added as its organiser would."""
        machines = f"/orgs/{org}/machines"
        added = site.send(self.organiser, "POST", machines, {"name": "Our own"})
        machine = Machine()
        try:
            machine.join(added["commands"]["standard"], added["token"])
            deadline = time.monotonic() + ONLINE_SECONDS
            while not self._online(machines, added["id"]):
                assert time.monotonic() < deadline, f"{org}'s machine is not online"
                time.sleep(1)
            yield
        finally:
            machine.remove()
            gone = f"{machines}/{added['id']}"
            site.send(self.organiser, "DELETE", gone, None)

    def _online(self, machines: str, machine: int) -> bool:
        listed = self.organiser.get(machines)
        return any(each["id"] == machine and each["online"] for each in listed)

    def org(self, name: str) -> str:
        org = f"{name}-{self.people.stamp}"
        site.make(self.organiser, "/orgs", {"name": org})
        return org


class Play:
    def __init__(self, on: Site, contest: Contest, first: int = 0) -> None:
        """`first` is where in the list of people this contest's begin, so that
        no one is in every contest."""
        self._site = on
        self._contest = contest
        self._first = first
        self._organiser = on.organiser
        self._formulas = site.Formulas(on.organiser, contest.speed)
        self._requests = {task: contest.request(task) for task in contest.tasks}
        self._files = {task: contest.files(task) for task in contest.tasks}
        self._settings = contest.settings
        self._marks: dict[tuple[str, str, int, str], str] = {}
        self._sent: list[tuple[str, str, int]] = []
        self._one_change = threading.Lock()
        self.played = Played(contest.name)
        self._org = self._path = ""
        self._contestants: dict[str, Playing] = {}

    def run(self) -> Played:
        self._org = self._site.org(self._contest.timeline["org"])
        theirs = self._contest.settings.get("machines") == "theirs"
        with self._site.machine(self._org) if theirs else nullcontext():
            self._run()
        return self.played

    def _run(self) -> None:
        self._open()
        self._enter()
        # Late enough for the clock to be moved before anything is due.
        before = min([0.0, *(self._real(each) for each in self._contest.events)])
        self._start = float(int(time.time() - before) + 15)
        self._write(self._settings, self._start)
        self._play()
        self._check_submissions()

    # Before it starts

    def _open(self) -> None:
        contest, org = self._contest, self._org
        name = contest.name[:24].rstrip("-")
        self._path = f"/orgs/{org}/contests/{name}"
        site.send(self._organiser, "POST", f"/orgs/{org}/contests", {"name": name})
        for task in contest.tasks:
            site.send(self._organiser, "POST", f"{self._path}/tasks", {"name": task})
        self._write(self._settings | {"state": "draft"}, time.time() + DAY)
        for task in contest.tasks:
            saved = self._save(task)
            site.wait_checked(self._organiser, self._task(task), saved)
        self._write(self._settings, time.time() + DAY)

    def _task(self, task: str) -> str:
        return f"{self._path}/tasks/{task}"

    def _save(self, task: str) -> int:
        request = self._formulas.task(self._requests[task])
        request["workflow"] = self._site.workflows.ensure(request["workflow"])
        rate = (request.get("submissions") or {}).get("rate")
        if rate:
            rate["per"] = max(1, round(rate["per"] / self._contest.speed))
        path = self._task(task)
        saved = site.save_task(self._organiser, path, request, self._files[task])
        assert saved.number is not None, f"{path} was refused: {saved.told}"
        return saved.number

    def _write(self, settings: Any, start: float) -> None:
        """The contest's settings, at the times they have when it starts at
        `start`."""
        settings = self._formulas.contest(settings)
        file = f"{self._path}/files/contest.yaml"
        body = {
            "content": dump(timed(settings, start, self._contest.speed)),
            "token": self._organiser.get(file)["token"],
        }
        site.taken(api.send_confirmed(self._organiser, "PUT", file, body))

    def _enter(self) -> None:
        taken: dict[str, int] = {}
        for index, contestant in enumerate(self._contest.contestants):
            kind, code, address = self._contest.way(index)
            pool = self._site.people.of(address)
            at = taken.get(address, self._first)
            members = [pool[(at + n) % len(pool)] for n in range(contestant.size)]
            taken[address] = at + contestant.size
            id_ = self._register(contestant, kind, code, members)
            self._contestants[contestant.name] = Playing(id_, members)
        for row in api.contestant_rows(self._organiser, self._path):
            if row["status"] == "pending":
                approve = f"{self._path}/organise/contestants/{row['id']}/approve"
                site.send(self._organiser, "POST", approve, {"confirm": True})

    def _register(
        self,
        contestant: read.Contestant,
        kind: str,
        code: str | None,
        members: list[Person],
    ) -> str:
        first, *others = members
        contestants = f"{self._path}/contestants"
        if kind == "invite":
            invite = {"username": first.username, "grants": "contestant"}
            site.send(self._organiser, "POST", f"{self._path}/invites", invite)
            self._accept(first, None)
            mine = first.caller.get(f"{contestants}/mine")["contestant"]
            if others:
                name = {"name": contestant.name}
                site.send(first.caller, "PUT", f"{contestants}/mine/name", name)
        else:
            most = (self._contest.settings.get("contestants") or {}).get("most", 1)
            body = {"code": code, "name": contestant.name if most > 1 else None}
            mine = site.send(first.caller, "POST", contestants, body)
        for other in others:
            invite = {"username": other.username}
            if kind == "invite":
                # Those a contest takes by invite are its organisers' to invite.
                invite |= {"grants": "contestant", "contestant": str(mine["id"])}
                site.send(self._organiser, "POST", f"{self._path}/invites", invite)
            else:
                site.send(first.caller, "POST", f"{contestants}/mine/invites", invite)
            self._accept(other, code)
        return str(mine["id"])

    def _accept(self, person: Person, code: str | None) -> None:
        for invite in person.caller.get("/me/invites"):
            where = invite["where"]
            if f"/orgs/{where['org']}/contests/{where['contest']}" == self._path:
                accept = f"/me/invites/{invite['id']}/accept"
                site.send(person.caller, "POST", accept, {"code": code})
                return
        raise AssertionError(f"{person.username} has no invite to {self._path}")

    # While it runs

    def _real(self, each: Mapping[str, Any]) -> float:
        return self._contest.real(each["at"])

    def _play(self) -> None:
        events = [*self._contest.events]
        looks = [*self._contest.expected["leaderboards"]]
        looks += self._contest.expected.get("pages") or []
        moments = [(self._real(each), 0, each) for each in events]
        moments += [(self._real(each), 1, each) for each in looks]
        moments.sort(key=lambda each: each[:2])
        done: list[Future[None]] = []
        with ThreadPoolExecutor(8) as pool:
            for at, looking, each in moments:
                early = UPLOADS_BEFORE if "submit" in each else 0
                if early and self._why_refused(each) == "closed":
                    # A file asked for before the close is still taken after it.
                    early = 0
                self._until(at - early)
                if looking:
                    later = [t for t, is_look, _ in moments if not is_look and t > at]
                    before = [*done]
                    done.append(
                        pool.submit(self._look, each, min(later, default=None), before)
                    )
                else:
                    does = self._submit if "submit" in each else self._change
                    done.append(pool.submit(does, each))
            for each_done in done:
                each_done.result()

    def _until(self, real: float) -> None:
        time.sleep(max(0.0, self._start + real - time.time()))

    def _submit(self, event: dict[str, Any]) -> None:
        name, who = event["submit"], event["who"]
        contestant = self._contestants[who].members[self._member(event)]
        inputs = site.inputs_of(
            self._requests[name], event, self._contest.programs(name)
        )
        expected = self._why_refused(event)
        where = f"{who}, {name} at {event['at']}"
        self.played.submissions += 1
        try:
            try:
                uploaded = site.uploaded(contestant, self._task(name), inputs)
            except site.Refused:
                # Too early for a task that opens in between.
                self._until(self._real(event))
                uploaded = site.uploaded(contestant, self._task(name), inputs)
            self._until(self._real(event))
            number = site.submit(contestant, self._task(name), uploaded)
        except site.Refused as refused:
            told = " ".join(words for _, words in refused.told)
            if expected is None:
                self.played.wrong.append(f"{where}: refused, {told}")
            elif WORDS[expected] not in told.lower():
                self.played.wrong.append(
                    f"{where}: refused as {told!r}, not {expected}"
                )
            else:
                self.played.refused += 1
            return
        self._sent.append((name, who, number))
        if expected is not None:
            self.played.wrong.append(
                f"{where}: taken as {number}, not refused, {expected}"
            )

    def _why_refused(self, event: Mapping[str, Any]) -> str | None:
        sent = event["at"], event["who"], event["submit"]
        for each in self._contest.expected["refused"]:
            if (each["at"], each["who"], each["task"]) == sent:
                return str(each["why"])
        return None

    def _member(self, event: Mapping[str, Any]) -> int:
        """Which of the contestant's people sends it: the one named, else each
        in turn."""
        listed = next(
            each
            for each in self._contest.timeline["contestants"]
            if event["who"] in (each, isinstance(each, dict) and each["name"])
        )
        if isinstance(listed, str):
            return 0
        if "member" in event:
            return int(listed["members"].index(event["member"]))
        mine = [
            e
            for e in self._contest.events
            if "submit" in e and e["who"] == event["who"]
        ]
        return mine.index(event) % len(listed["members"])  # type: ignore[arg-type]

    def _change(self, event: dict[str, Any]) -> None:
        if "mark" in event and "manager" not in event:
            contestant = self._contestants[event["who"]].members[0].caller
            for number in event["numbers"]:
                marks = f"{self._task(event['mark'])}/marks/{number}"
                site.send(contestant, "PUT", marks, None)
            return
        with self._one_change:
            does = {
                "change-task": self._change_task,
                "change-contest": self._change_contest,
                "release": self._release,
                "end-freeze": self._end_freeze,
                "extend": self._extend,
                "enter": self._enter_mark,
            }
            does[event["manager"]](event)

    def _change_task(self, event: dict[str, Any]) -> None:
        task = event["task"]
        self._requests[task] = read.changed(
            self._requests[task], event.get("set") or {}
        )
        if "problem" in event:
            self._files[task] = read.problem(event["problem"])
        saved = self._save(task)
        site.wait_checked(self._organiser, self._task(task), saved)

    def _change_contest(self, event: dict[str, Any]) -> None:
        self._settings = read.changed(self._settings, event["set"])
        self._write(self._settings, self._start)

    def _release(self, event: dict[str, Any]) -> None:
        release = f"{self._task(event['task'])}/results/release"
        site.send(self._organiser, "POST", release, {"confirm": True})

    def _end_freeze(self, _: dict[str, Any]) -> None:
        end = f"{self._path}/freeze/end"
        site.send(self._organiser, "POST", end, {"confirm": True})

    def _extend(self, event: dict[str, Any]) -> None:
        by = round(read.seconds(event["by"]) / self._contest.speed)
        contestant = self._contestants[event["who"]].id
        extension = f"{self._path}/organise/contestants/{contestant}/extension"
        body = {"seconds": by, "tasks": event["tasks"], "confirm": True}
        site.send(self._organiser, "PUT", extension, body)

    def _enter_mark(self, event: dict[str, Any]) -> None:
        task, who, number = event["task"], event["who"], event["number"]
        key = (task, who, number, event["value"])
        entries = f"{self._task(task)}/organise/submissions/{number}/entries"
        mark = str(event["mark"])
        body = {"value": event["value"], "mark": mark, "seen": self._marks.get(key)}
        contestant = self._contestants[who].id
        site.send(self._organiser, "POST", f"{entries}?contestant={contestant}", body)
        self._marks[key] = mark

    # What it shows

    def _look(
        self, look: dict[str, Any], next_event: float | None, before: list[Future[None]]
    ) -> None:
        self.played.looks += 1
        wait(before)
        began = time.time()
        failed = self._settle(
            self._start + next_event if next_event is not None else None
        )
        self.played.waited = max(self.played.waited, time.time() - began)
        name = look.get("look") or f"{look['who']}'s {look['task']} {look['number']}"
        if failed:
            self.played.wrong.append(f"{name}: {failed} gradings have no result")
        wrong = self._page(look) if "number" in look else self._leaderboard(look)
        if next_event is not None and time.time() > self._start + next_event:
            self.played.unsettled.append(name)
        else:
            self.played.wrong += wrong

    def _settle(self, until: float | None) -> int:
        """Until nothing waits to be graded, or it is too late for the look.
        How many ended with no result."""
        while True:
            waiting = self._organiser.get(f"{self._path}/gradings/queue")
            regrades = self._organiser.get(f"{self._path}/gradings/regrades")
            busy = waiting["queued"] + waiting["dispatched"]
            # Those the queue no longer counts, since a machine has them.
            running = f"{self._path}/gradings?status=running&limit=1"
            busy += len(self._organiser.get(running))
            busy += sum(each["running"] for each in regrades)
            busy = busy or self._works_out()
            if not busy or (until is not None and time.time() > until):
                return int(waiting["failed"])
            time.sleep(2)

    def _works_out(self) -> bool:
        """Whether a value is still being worked out by a program, which the
        queue does not count."""
        for task, who, number in self._sent:
            names = site.worked_out(self._requests[task])
            if names:
                page = f"{self._task(task)}/organise/submissions/{number}"
                found = self._organiser.get(
                    f"{page}?contestant={self._contestants[who].id}"
                )
                values = found["grading"]["run_values"]
                if any(each["waiting"] and each["name"] in names for each in values):
                    return True
        return False

    def _leaderboard(self, look: dict[str, Any]) -> list[str]:
        """As the one the look names sees it. `everyone` is a visitor who is
        not signed in, where the contest lets one see it."""
        key, viewer = look["leaderboard"], look.get("as", "organisers")
        path = f"{self._path}/leaderboards/{key}"
        people = self._site.people
        names = {each.id: name for name, each in self._contestants.items()}

        def seen(caller: api.Caller, path: str = path) -> dict[str, dict[str, Any]]:
            found = caller.request.get(api.API + path)
            if found.status == 404:
                return {}
            rows = api.answer(found, path)["rows"]
            return {names[row["contestant"]["id"]]: cells_of(row) for row in rows}

        if viewer == "organisers":
            got = seen(self._organiser)
        elif viewer in self._contestants:
            got = seen(self._contestants[viewer].members[0].caller)
        elif self._settings["visibility"] == "everyone":
            name = self._path.rpartition("/")[2]
            public = f"/public/contests/{self._org}/{name}/leaderboards/{key}"
            got = seen(people.nobody, public)
        elif self._settings["visibility"] == "signed-in":
            got = seen(people.outsider.caller)
        else:
            # Only contestants see it, each their own row as nobody else does.
            one, other, *_ = self._contestants
            got = seen(self._contestants[one].members[0].caller)
            theirs = seen(self._contestants[other].members[0].caller)
            got |= {one: theirs[one]} if one in theirs else {}
        return compare.rows_differ(f"{look['look']} at {look['at']}", look["rows"], got)

    def _page(self, look: dict[str, Any]) -> list[str]:
        """A contestant's own page of a submission, runs as they are listed."""
        contestant = self._contestants[look["who"]].members[0].caller
        path = f"{self._task(look['task'])}/submissions/{look['number']}"
        grading = contestant.get(path)["grading"]
        where = f"{path} at {look['at']}"
        values = {each["name"]: value_of(each) for each in grading["run_values"]}
        wrong = (
            []
            if values.keys() <= look["values"].keys()
            else [f"{where}: shows {values}"]
        )
        wrong += compare.differs(where, look["values"], values)
        titles = titles_of(self._requests[look["task"]]["workflow"])
        runs = [shown_of(each, titles) for each in grading["runs"]]
        if len(runs) != len(look["runs"]):
            wrong.append(f"{where}: {runs}, not {look['runs']}")
        for n, (want, got) in enumerate(zip(look["runs"], runs, strict=False), 1):
            wrong += compare.differs(f"{where}, run {n}", want, got)
            if more := got.keys() - want.keys():
                wrong.append(f"{where}, run {n}: shows {sorted(more)} too")
        return wrong

    def _check_submissions(self) -> None:
        """Every submission's runs and values, as its task last was."""
        for each in self._contest.expected["submissions"]:
            who, task, number = each["who"], each["task"], each["number"]
            where = f"{who}, {task} {number}"
            contestant = self._contestants[who].id
            try:
                by_program = site.worked_out(self._requests[task])
                path = self._task(task)
                got = site.graded(self._organiser, path, contestant, number, by_program)
            except AssertionError as error:
                self.played.wrong.append(f"{where}: {error}")
                continue
            titles = titles_of(self._requests[task]["workflow"])
            words = words_of(got, titles)
            if words != read.spread(each["runs"]):
                self.played.wrong.append(
                    f"{where}: runs are {words}, not {each['runs']}"
                )
            values = {value["name"]: value_of(value) for value in got["run_values"]}
            want = each["values"]
            if "trimmed_ms" in values:
                want = want | {"trimmed_ms": trimmed(got["runs"], titles)}
            self.played.wrong += compare.differs(where, want, values)


def trimmed(runs: list[Any], titles: Mapping[str, str]) -> Fraction:
    """The mean of a submission's times but the least and the most, which is
    all that can be expected of a time: it depends on the machine."""
    shown = [shown_of(run, titles) for run in runs]
    times = sorted(
        Fraction(run["wall_time_ms"])
        for run in shown
        if run["input"] == "timed/measurements.txt"
    )
    return sum(times[1:-1], Fraction()) / (len(times) - 2)


def value_of(each: Mapping[str, Any]) -> Any:
    outcome = each.get("outcome")
    return outcome["word"] if outcome else each.get("text") or each["number"]


def cells_of(row: Mapping[str, Any]) -> dict[str, Any]:
    cells = {each["column"]: value_of(each) for each in row["cells"]}
    return {"place": row["place"], "frozen": row["frozen"] or None, **cells}


def shown_of(run: Mapping[str, Any], titles: Mapping[str, str]) -> dict[str, Any]:
    """A run by its own files and each output of it that is shown."""
    found = {
        name: value["file"] if isinstance(value, dict) and "file" in value else value
        for name, value in run["key"].items()
    }
    found |= {titles[each["title"]]: each["number"] for each in run["reports"]}
    return found | {titles[each["title"]]: each["word"] for each in run["outcomes"]}


def titles_of(use: str) -> dict[str, str]:
    """Each output of the workflow by the title it is shown under."""
    outputs = read.workflow_request(use).get("outputs") or {}
    return {
        (each.get("title") or name if isinstance(each, dict) else name): name
        for name, each in outputs.items()
    }


def words_of(grading: Mapping[str, Any], titles: Mapping[str, str]) -> list[str]:
    """How each run went, in one word."""
    found = []
    once = {name: each["word"] for name, each in grading["once"]["outcomes"].items()}
    for run in grading["runs"]:
        outcomes = once | {titles.get(o["title"]): o["word"] for o in run["outcomes"]}
        if run["state"]:
            found.append(run["state"])
        elif grading["compiled"] == 0:
            found.append("compile_error")
        elif outcomes.get("ended", "finished") != "finished":
            found.append(outcomes["ended"])
        else:
            found.append(outcomes.get("verdict", "finished"))
    return found


def timed(settings: Any, start: float, speed: int) -> Any:
    """`settings` with each time counted from `start` made one the site takes.
    A way in that opened long before is open now, and none closes before the
    contest starts, since registering is done just before."""

    def at(moment: str) -> str:
        real = start + read.seconds(moment) / speed
        return datetime.fromtimestamp(round(real), UTC).strftime(api.WHEN)

    settings = settings | {"start": at(settings["start"]), "end": at(settings["end"])}
    registration = dict(settings["registration"])
    if "opens" in registration:
        opened = min(
            start + read.seconds(registration["opens"]) / speed, time.time() - 60
        )
        registration["opens"] = datetime.fromtimestamp(opened, UTC).strftime(api.WHEN)
    if "closes" in registration:
        early = registration["closes"].startswith("-")
        registration["closes"] = at("0:00:00" if early else registration["closes"])
    settings["registration"] = registration
    if freeze := settings.get("freeze"):
        settings["freeze"] = {
            name: when if when == "organisers" else at(when)
            for name, when in freeze.items()
        }
    settings["tasks"] = [
        {
            k: at(v) if k in ("release_at", "due", "closes") else v
            for k, v in task.items()
        }
        for task in settings["tasks"]
    ]
    return settings

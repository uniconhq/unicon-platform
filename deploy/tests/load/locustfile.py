"""Contestants in one contest, each in a browser of their own: they arrive
within a minute, look around, and most hand in as it closes and then watch the
leaderboard. `rush.py` starts it; what it reads is in `pages.py`."""

from __future__ import annotations

import itertools
import math
import random
import re
import time
from argparse import Namespace
from collections.abc import Iterator, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

import gevent
from gevent.event import Event
from locust import FastHttpUser, events, task
from locust.contrib.fasthttp import FAILURE_EXCEPTIONS
from locust.env import Environment
from locust.exception import StopUser

from tests.crowd.contest import RUNS, Contest
from tests.crowd.ledger import Ledger, hand_in
from tests.crowd.people import Crowd, address
from tests.e2e import api
from tests.load import pages
from tests.load.pages import Page, Read
from tests.load.phases import ARRIVE, RUSH, STAY, phase

ASSETS = re.compile(r'(?:src|href)="(/assets/[^"]+)"')
NAMED = re.compile(r"/[0-9a-f-]{36}(?=/|$)")


def arguments(parser: Any) -> None:
    parser.add_argument("--people", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)


class Shared:
    """What every contestant reads, set as the test starts."""

    crowd: Crowd
    contest: Contest
    ledger: Ledger
    numbers: Iterator[int]


def begin(environment: Environment, **_: object) -> None:
    asked = environment.parsed_options or Namespace()
    Shared.crowd = Crowd(asked.people)
    Shared.contest = Contest.read(asked.run / "contest.json")
    Shared.ledger = Ledger(asked.run / "sent.jsonl")
    Shared.numbers = itertools.count(1)


events.init_command_line_parser.add_listener(arguments)  # type: ignore[no-untyped-call]
events.test_start.add_listener(begin)  # type: ignore[no-untyped-call]


class Answer:
    """Locust's answer, by the names Playwright gives one, which is how the API
    helpers read it."""

    def __init__(self, response: Any) -> None:
        self.ok = 200 <= response.status_code < 300
        self.status = response.status_code
        self.headers = response.headers
        self._response = response

    def text(self) -> str:
        return str(self._response.text)

    def json(self) -> Any:
        return self._response.json()


class Request:
    """The part of Playwright's request context the API helpers use, measured by
    Locust under the route's name and the phase of the contest."""

    def __init__(self, user: Contestant, headers: Mapping[str, str]) -> None:
        self._user = user
        self._headers = headers

    def get(self, url: str) -> Answer:
        return self.fetch(url)

    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        data: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> Answer:
        path = url.removeprefix(str(self._user.host))
        body = {"data": data} if isinstance(data, bytes) else {"json": data}
        sent = {**self._headers, **(headers or {})}
        name = self._user.named(path)
        given = body if data is not None else {}
        response = self._user.client.request(
            method, path, name=name, headers=sent, **given
        )
        if response.status_code == 0:
            raise ConnectionError(str(getattr(response, "error", "no answer")))
        return Answer(response)


class Contestant(FastHttpUser):
    network_timeout = 60
    connection_timeout = 30

    def on_start(self) -> None:
        self.number = next(Shared.numbers)
        self.random = random.Random(self.number)
        self.contest = Shared.contest
        member = Shared.crowd.members[self.number]
        cookies = "; ".join(f"{k}={v}" for k, v in member.cookies.items())
        self.headers = {"Cookie": cookies, **address(self.number)}
        self.person = member.person(Request(self, self.headers))
        self.page: Page = ()
        self.task_name = self.random.choice(self.contest.tasks)
        self.due: dict[Read, float] = {}
        self.read_at: dict[str, float] = {}
        self.gradings_read = 0.0
        self.sooner = Event()

    @task
    def take_part(self) -> None:
        start, end = self.contest.start, self.contest.end
        self.wait_until(start + self.random.uniform(0, ARRIVE))
        self.load_app()
        stream = gevent.spawn(self.listen)
        self.open(pages.HOME, pages.SHELL)
        self.stay(time.time() + self.random.uniform(15, 45))
        self.open(pages.TASK)
        kind = self.number % 10
        if kind in (0, 1):
            self.stay(self.random.uniform(time.time(), end - RUSH))
            self.submit()
        elif kind in (2, 3):
            self.stay(self.random.uniform(time.time(), end - RUSH))
            self.open(pages.LEADERBOARDS)
        elif kind < 8:
            # More and more of them towards the end, the last with 10 s to spare.
            latest = end - 10
            self.stay(self.random.triangular(end - RUSH, latest, latest))
            self.submit()
        self.stay(end + self.random.uniform(5, 30))
        self.open(pages.LEADERBOARDS)
        self.stay(end + STAY)
        stream.kill()
        raise StopUser

    def named(self, path: str) -> str:
        """The route of `path`, after the phase the contest is in."""
        path = path.removeprefix("/api/v1").partition("?")[0]
        path = path.replace(self.contest.path, "{contest}")
        path = re.sub(r"^\{contest\}/tasks/[^/]+", "{task}", path)
        return f"{phase(self.contest)} {NAMED.sub('/{id}', path)}"

    def wait_until(self, moment: float) -> None:
        gevent.sleep(max(0.0, moment - time.time()))

    def load_app(self) -> None:
        """The page itself and its scripts, which the browser has not kept."""
        path = f"/contests/{self.contest.org}/{self.contest.name}"
        name = f"{phase(self.contest)} the app"
        found = self.client.get(path, name=name, headers=self.headers)
        for asset in ASSETS.findall(found.text or ""):
            self.client.get(asset, name=name, headers=self.headers)

    # What the open page reads

    def open(self, page: Page, shell: Page = ()) -> None:
        """All it reads at once, counted together as one page."""
        began = time.time()
        self.page = page
        shared = {read: at for read, at in self.due.items() if read in pages.SHELL}
        self.due = shared
        fresh = [
            read
            for read in (*shell, *page)
            if began - self.read_at.get(self.path(read), 0) > pages.KEPT
        ]
        for read in page:
            self.due[read] = began + pages.KEPT
        if not fresh:
            return
        gevent.joinall([gevent.spawn(self.read, read) for read in fresh])
        self.environment.events.request.fire(
            request_type="PAGE",
            name=f"{phase(self.contest)} {self.named_page(page)}",
            response_time=(time.time() - began) * 1000,
            response_length=0,
        )

    @staticmethod
    def named_page(page: Page) -> str:
        names = {pages.HOME: "home", pages.TASK: "task"}
        return names.get(page, "leaderboards")

    def path(self, read: Read) -> str:
        return read.path.format(
            contest=self.contest.path, task=self.contest.task(self.task_name)
        )

    def read(self, read: Read) -> None:
        path = self.path(read)
        again = 60.0
        try:
            found = self.person.caller.request.get(f"{api.API}{path}")
            if found.ok:
                again = read.again(found.json())
        except ConnectionError:
            pass
        now = time.time()
        self.read_at[path] = now
        due = now + again
        if read.at_the_end and now < self.contest.end:
            wait = self.random.uniform(0, pages.AT_THE_END)
            due = min(due, self.contest.end + wait)
        self.due[read] = due

    def stay(self, until: float) -> None:
        """On the page that is open, reading again what is due."""
        while (now := time.time()) < until:
            read = min(self.due, key=lambda each: self.due[each])
            if self.due[read] <= now:
                self.read(read)
                continue
            self.sooner.clear()
            self.sooner.wait(min(self.due[read], until) - now)

    def listen(self) -> None:
        """The live stream, opened again when it drops."""
        headers = {**self.headers, "Accept": "text/event-stream"}
        while True:
            name = f"{phase(self.contest)} /live"
            with suppress(*FAILURE_EXCEPTIONS):
                lines = self.client.iter_lines(
                    "/api/v1/live", name=name, headers=headers
                )
                for line in lines:
                    if line.strip() == "event: grading":
                        self.hear_of_grading()
            gevent.sleep(pages.STREAM_AGAIN * (1 + random.random()))

    def hear_of_grading(self) -> None:
        now = time.time()
        at = max(now + pages.GATHERED, self.gradings_read + pages.GRADINGS_APART)
        self.gradings_read = at
        for read in self.page:
            if read.on_grading:
                self.due[read] = min(self.due.get(read, math.inf), at)
        self.sooner.set()

    def submit(self) -> None:
        right = self.random.randint(0, RUNS)
        contest, name = self.contest, self.task_name
        Shared.ledger.add(hand_in(self.person, contest, name, right))
        listed = next(each for each in pages.TASK if "submissions" in each.path)
        self.due[listed] = time.time()

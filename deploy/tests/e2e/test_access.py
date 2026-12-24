"""Who may see and do what, over every route of the backend: a running site is
asked as each kind of person in each state of a contest, and its answers are
compared with access/table.yaml. A route the table does not name fails here."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from typing import Any

import httpx
import pytest

from tests.e2e import api
from tests.e2e.access.world import TABLE, World, in_backend
from tests.e2e.stack import APP, needs_stack

pytestmark = [needs_stack]

AT_ONCE = 8
RANKS = ["observer", "manager", "admin"]
PLACES = ["task", "contest", "org"]
ROLES_ASKED_IN = "public, running"
UNREADABLE = "not a body any route takes"
TURNED_AWAY = {"unauthenticated", "forbidden", "user_changed"}
NOWHERE = "nowhere"
SERVED = """
import json
from fastapi.routing import APIRoute, iter_route_contexts
from unicon.http.main import create_app
print(json.dumps({
    context.original_route.operation_id or context.original_route.name:
        [sorted(context.original_route.methods), context.path]
    for context in iter_route_contexts(create_app().routes)
    if isinstance(context.original_route, APIRoute)
}))
"""


@dataclass(frozen=True)
class Ask:
    route: str
    method: str
    address: str
    body: str = ""

    @classmethod
    def of(cls, line: str) -> Ask:
        """`getTask GET {task}`, with what to send when it matters."""
        return cls(*line.split(maxsplit=3))

    @property
    def downloads(self) -> bool:
        return self.address.startswith(("{files}", "/-/downloads"))


@dataclass(frozen=True)
class Case:
    """What one person is asked about, and how they should be answered."""

    person: str
    ask: Ask
    answered: str


# What the table says


def named(who: str) -> set[str]:
    people = set(TABLE["people"])
    groups = TABLE["groups"] | {
        "nobody": [],
        "everyone": people,
        "signed in": people - {"visitor"},
    }
    found = {each for name in who.split(" + ") for each in groups.get(name, [name])}
    assert found <= people, who
    return found


def let_in_at(door: str, state: str) -> set[str]:
    return named(TABLE["doors"][door]["opens"].get(state, "nobody"))


def holders(role: str, place: str) -> set[str]:
    """A role reaches everything in its place, and may do what those below it
    may."""
    return {
        name
        for name, held in TABLE["people"].items()
        if held
        and RANKS.index(held["role"]) >= RANKS.index(role)
        and PLACES.index(held["at"]) >= PLACES.index(place)
    }


def cases(state: str) -> Iterator[Case]:
    for door in TABLE["doors"].values():
        if state in door["opens"]:
            let_in = named(door["opens"][state])
            signs_in = door.get("visitors") != "refused"
            yield from _cases(door["ask"], let_in, door["refused"], signs_in)
    if state == ROLES_ASKED_IN:
        for needed, lines in TABLE["roles"].items():
            role, _, _, place = needed.split()
            yield from _cases(lines, holders(role, place), "forbidden", True)
        for line in TABLE["visitor alone"]:
            yield Case("visitor", Ask.of(line), "sign in")
        yield from _cases(TABLE["site alone"], set(), "no such page", False)


def _cases(
    lines: list[str], let_in: set[str], refused: str, visitors_sign_in: bool
) -> Iterator[Case]:
    for ask in map(Ask.of, lines):
        for person in TABLE["people"]:
            answered = refused
            if person in let_in:
                answered = "let in"
            elif ask.downloads:
                answered = "no such page"
            elif person == "visitor" and visitors_sign_in:
                answered = "sign in"
            yield Case(person, ask, answered)


def readers(word: dict[str, Any], state: str) -> set[str]:
    states = list(TABLE["states"])
    if states.index(state) < states.index(word.get("since", states[0])):
        return set()
    found = named(word.get("opens", {}).get(state, "nobody"))
    for door in word.get("doors", []):
        found |= let_in_at(door, state)
    if state == ROLES_ASKED_IN and "kept" in word:
        found |= holders("observer", word["kept"])
    return found


# Asking


@dataclass(frozen=True)
class Told:
    status: int
    text: str

    def __str__(self) -> str:
        return f"{self.status} {self.text[:200]}"

    @property
    def code(self) -> str | None:
        """The backend's name for a refusal."""
        try:
            body = json.loads(self.text)
        except ValueError:
            return None
        return body.get("code") if isinstance(body, dict) else None


class Site:
    def __init__(self, world: World) -> None:
        self._world = world
        self._told_before = cache(self._send)

    def ask(self, case: Case) -> Told:
        return self._send(case.person, self._filled(case.ask))

    def _filled(self, ask: Ask, missing: str = "") -> Ask:
        """With the places its address names, or, when `missing` is given, one
        that is not there: another contest, another task, or the last thing the
        address itself names."""
        address, body = ask.address, ask.body
        if missing == "last":
            last = r"(leaderboards|tasks|runs)/\w+"
            address = re.sub(last, rf"\1/{NOWHERE}", address)
        other = {missing: NOWHERE} if missing in ("contest", "task") else {}
        for key, value in self._world.places(**other).items():
            address = address.replace(f"{{{key}}}", value)
            body = body.replace(f"{{{key}}}", value)
        return Ask(ask.route, ask.method, address, body)

    def _send(self, person: str, ask: Ask) -> Told:
        """A change is sent with a body no route takes, unless the table gives
        one."""
        caller = self._world.people[person].caller
        body = json.loads(ask.body) if ask.body else UNREADABLE
        answer = caller.request.fetch(
            APP + ask.address,
            method=ask.method,
            data=None if ask.method == "GET" else body,
            headers=api.ORIGIN | caller.headers,
        )
        return Told(answer.status, answer.text())

    def _like_missing(self, case: Case, told: Told, *parts: str) -> bool:
        """Whether they were told just what they are of something not there."""
        asked = self._filled(case.ask)
        for part in parts:
            other = self._filled(case.ask, part)
            if other == asked:
                continue
            of_missing = self._told_before(case.person, other)
            name = self._world.names.get(part, "")
            if told.text == of_missing.text.replace(NOWHERE, name):
                return True
        return False

    def is_right(self, case: Case, told: Told, *, sees_contest: bool) -> bool:
        match case.answered:
            case "let in" if case.ask.downloads:
                return told.status == 200
            case "let in":
                return (
                    told.status < 500
                    and told.code not in TURNED_AWAY
                    and not (
                        told.status == 404
                        and self._like_missing(case, told, "contest", "task", "last")
                    )
                )
            case "sign in":
                return (told.status, told.code) == (401, "unauthenticated")
            case "forbidden":
                names_contest = self._filled(case.ask, "contest") != self._filled(
                    case.ask
                )
                return told.code == "forbidden" and (
                    not names_contest or self._like_missing(case, told, "contest")
                )
            case "nothing":
                return (told.status, told.text) == (200, "[]")
            case "no such page":
                return told.status == 404
            case "not there":
                parts = ["contest", "task", "last"] if sees_contest else ["contest"]
                return told.status == 404 and self._like_missing(case, told, *parts)
            case _:
                raise AssertionError(case)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return World(tmp_path_factory.mktemp("access"))


def test_the_table_names_every_route_the_backend_serves() -> None:
    lines = [*TABLE["visitor alone"], *TABLE["site alone"]]
    for listed in TABLE["roles"].values():
        lines += listed
    for door in TABLE["doors"].values():
        lines += door["ask"]
    asks = [Ask.of(line) for line in lines]
    served = json.loads(in_backend(SERVED))

    assert {ask.route for ask in asks} == served.keys()
    for ask in asks:
        methods, path = served[ask.route]
        assert ask.method in methods, ask
        assert re.fullmatch(_pattern(path), _example(ask)), (ask, path)


def _pattern(path: str) -> str:
    return re.sub(r"\{\w+\}", "[^/]+", re.sub(r"\{\w+:path\}", ".+", path))


def _example(ask: Ask) -> str:
    """The address with names in its places."""
    address = ask.address.partition("?")[0]
    examples = {
        "names": "o/c",
        "org": "/api/v1/orgs/o",
        "contest": "/api/v1/orgs/o/contests/c",
        "task": "/api/v1/orgs/o/contests/c/tasks/t",
        "files": "/-/downloads/o/c/t",
        "workflow": "/api/v1/workflows/o/w",
        "workflow_name": "/workflows/o/w",
    }
    for key, example in examples.items():
        address = address.replace(f"{{{key}}}", example)
    return address


def test_each_person_sees_and_does_what_the_table_says(world: World) -> None:
    site = Site(world)
    wrong = []
    for state in TABLE["states"]:
        world.enter(state)
        wrong += wrong_in(site, world, state)
    assert not wrong, "\n".join([f"{len(wrong)} wrong", *wrong])


def wrong_in(site: Site, world: World, state: str) -> list[str]:
    asked = list(cases(state))
    sees_contest = set[str]().union(
        *(
            let_in_at(door, state)
            for door in (
                "the contest",
                "the contest, signed out",
                "one's own place in the contest",
                "the list of leaderboards",
            )
        )
    )

    def ask(case: Case) -> tuple[Told, bool]:
        told = site.ask(case)
        return told, site.is_right(case, told, sees_contest=case.person in sees_contest)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        answers = list(pool.map(ask, asked))
    wrong = [
        f"{state}: {case.person} at {case.ask.route} {case.ask.address} "
        f"should be answered `{case.answered}`: {told}"
        for case, (told, right) in zip(asked, answers, strict=True)
        if not right
    ]
    read: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
    for case, (told, _) in zip(asked, answers, strict=True):
        for name, word in world.words.items():
            if re.search(rf"(?<![\w.]){word}(?!\w)", told.text):
                read[name, case.person].add(case.ask.route)
    for name, word in TABLE["words"].items():
        should = readers(word, state)
        for person in TABLE["people"]:
            routes = read[name, person]
            if bool(routes) != (person in should):
                at = f"at {', '.join(sorted(routes))}" if routes else "nowhere"
                wrong.append(f"{state}: {person} reads {name} {at}")
    return wrong


@pytest.mark.parametrize(("line", "status"), TABLE["forgejo"].items())
def test_forgejo_is_reached_only_to_sign_in_and_to_fetch(
    line: str, status: int
) -> None:
    method, address = line.split()
    forgejo = httpx.get(f"{api.API}/auth/forgejo-url").json()["url"]
    lfs = "/lfs/" in line
    kind = "application/vnd.git-lfs+json"
    headers = {"Accept": kind, "Content-Type": kind} if lfs else {}
    body = json.dumps({"operation": "download", "objects": []}) if lfs else None

    told = httpx.request(method, forgejo + address, headers=headers, content=body)

    assert told.status_code == status


@pytest.mark.parametrize("username", ["somebody", "unicon-backend"])
def test_git_takes_no_persons_password(username: str) -> None:
    forgejo = httpx.get(f"{api.API}/auth/forgejo-url").json()["url"]
    address = f"{forgejo}/some/repo.git/info/refs?service=git-upload-pack"

    assert httpx.get(address, auth=(username, "a password")).status_code == 404

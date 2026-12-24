"""The people, the contest and the words table.yaml is about, on a running
site: made once, then taken from state to state."""

from __future__ import annotations

import subprocess
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from tests.e2e import api, stack
from tests.examples import site
from tests.examples.people import People, Person
from tests.sample_site.contests import dump

HERE = Path(__file__).parent
TABLE = api.request_of((HERE / "table.yaml").read_text())
DAY = timedelta(days=1)
PUBLIC_LIST_KEPT = 31
"""Seconds after which the list of public contests, which the server keeps for
half a minute, no longer holds one that was."""
FILES = {
    "statement.md": "the statement",
    "guide.txt": "the guide",
    "public/lamp.txt": "the lamp",
    "runs/sample.txt": "the sample's input",
    "runs/after.txt": "the input shown after the deadline",
    "runs/released.txt": "the input shown once results are released",
    "runs/never.txt": "the input never shown",
}
"""The files of a task and the word each holds."""
PROMOTE = """
import os, sys, httpx
httpx.patch(
    os.environ["UNICON_FORGEJO_INTERNAL_URL"] + "/api/v1/admin/users/" + sys.argv[1],
    headers={"Authorization": "token " + os.environ["UNICON_FORGEJO_ADMIN_TOKEN"]},
    json={"admin": True},
).raise_for_status()
"""


def in_backend(program: str, *arguments: str) -> str:
    run = [*stack.COMPOSE, "exec", "-T", "backend", "python", "-c", program]
    done = subprocess.run(
        [*run, *arguments], cwd=stack.DEPLOY, check=True, capture_output=True, text=True
    )
    return done.stdout


def publish_workflow(maker: api.Caller, org: str) -> str:
    """The workflow that gives a paper the number it begins with, as `org`'s
    own; the name a task uses it by."""
    path = f"/workflows/{org}/score"
    site.send(maker, "POST", "/workflows", {"owner": org, "name": "score"})
    api.save_draft(maker, path, HERE / "workflow", {})
    site.send(maker, "POST", f"{path}/versions", {"version": "v1"})
    return f"{org}/score@v1"


def publish_task(maker: api.Caller, task: str, request: Any, folder: Path) -> None:
    request = site.Formulas(maker).task(request)
    saved = site.save_task(maker, task, request, folder)
    assert saved.number is not None, saved.told
    site.wait_checked(maker, task, saved.number)


class World:
    def __init__(self, folder: Path) -> None:
        """`folder` is where the files it uploads are written first."""
        names = [name for name in TABLE["people"] if name != "visitor"]
        people = People({"": len(names)})
        self.people = dict(zip(names, people.of(""), strict=True))
        self.people["visitor"] = Person("", people.nobody)
        self._maker = people.organiser.caller
        self.stamp = people.stamp
        self.words = {
            name: str(word.get("number") or f"planted{n:02}x{self.stamp}")
            for n, (name, word) in enumerate(TABLE["words"].items())
        }
        self._folder = folder
        self._start = datetime.now(UTC) - timedelta(minutes=1)
        self._freeze: datetime | None = None
        self._end: datetime | None = None
        self.names = {
            "org": f"access-org-{self.stamp}",
            "contest": f"access-{self.stamp}",
            "task": "open",
        }
        self._make()
        self._enter_people()

    # What the table's addresses stand for

    def places(self, **other: str) -> dict[str, str]:
        """With `other` names in place of the contest's own, the addresses of
        something that is not there."""
        names = self.names | other
        org = f"/api/v1/orgs/{names['org']}"
        contest = f"{org}/contests/{names['contest']}"
        workflow = f"/workflows/{self.names['org']}/score"
        return {
            "names": f"{names['org']}/{names['contest']}",
            "org": org,
            "contest": contest,
            "task": f"{contest}/tasks/{names['task']}",
            "files": f"/-/downloads/{names['org']}/{names['contest']}/{names['task']}",
            "workflow": f"/api/v1{workflow}",
            "workflow_name": workflow,
            "contestant": self._contestants["bob"],
            "carol": self._contestants["carol"],
            "removed": self._contestants["removed"],
            "asker": f"contestant{uuid.UUID(self._contestants['bob']).hex}",
            "version": self._version,
            "absent": str(uuid.UUID(int=1)),
            "digest": "0" * 64,
        }

    # Making it

    def _send(self, method: str, path: str, body: object = None) -> Any:
        return site.send(self._maker, method, path, body)

    def _planted(self, text: str) -> str:
        for name, word in self.words.items():
            text = text.replace(f"${name}", word)
        return text

    def _make(self) -> None:
        org = self.names["org"]
        self._org = f"/orgs/{org}"
        self._contest = f"{self._org}/contests/{self.names['contest']}"
        self._send("POST", "/orgs", {"name": org})
        self._send("POST", f"{self._org}/contests", {"name": self.names["contest"]})
        self._workflow = publish_workflow(self._maker, org)
        settings = api.request_of(self._planted((HERE / "contest.yaml").read_text()))
        self._settings = site.Formulas(self._maker).contest(settings)
        self._version = self._publish_task(self._contest, "open", FILES)
        title = self.words["the later task's title"]
        later = dict.fromkeys(FILES, "the later task's statement")
        self._publish_task(self._contest, "later", later, title)

    def _publish_task(
        self, contest: str, name: str, files: dict[str, str], title: str | None = None
    ) -> str:
        """Save the task with `files`, each holding the word it names; the
        version it was published at."""
        task = f"{contest}/tasks/{name}"
        self._send("POST", f"{contest}/tasks", {"name": name})
        folder = self._folder / task.strip("/")
        for path, word in files.items():
            file = folder / path
            file.parent.mkdir(parents=True, exist_ok=True)
            # The path tells apart the runs of a task whose words are one.
            file.write_text(f"{self.words.get(word, word)} {path}\n")
        request = api.request_of(self._planted((HERE / "task.yaml").read_text()))
        request["workflow"] = self._workflow
        request["name"] = title or request["name"]
        publish_task(self._maker, task, request, folder)
        return str(self._maker.get(f"{task}/publications")[0]["version"])

    def _write(self, state: dict[str, Any]) -> None:
        now = datetime.now(UTC)
        start = self._start if state["start"] == "past" else now + DAY
        end = self._end if state.get("end") == "past" else now + 2 * DAY
        assert end is not None
        later = {"id": "later", "release_at": _at(end), "closes": _at(end)}
        settings = self._settings | {
            "state": state["state"],
            "visibility": state["visibility"],
            "start": _at(start),
            "end": _at(end),
            "tasks": [*self._settings["tasks"], later],
        }
        if state.get("freeze"):
            assert self._freeze is not None
            settings["freeze"] = {"from": _at(self._freeze), "until": "organisers"}
        path = f"{self._contest}/files/contest.yaml"
        body = {"content": dump(settings), "token": self._maker.get(path)["token"]}
        site.taken(api.send_confirmed(self._maker, "PUT", path, body))

    # The people in it

    def _enter_people(self) -> None:
        for name, person in self.people.items():
            if role := TABLE["people"][name]:
                self._send(
                    "POST",
                    {
                        "org": self._org,
                        "contest": self._contest,
                        "task": f"{self._contest}/tasks/open",
                    }[role["at"]]
                    + "/roles",
                    {"username": person.username, "role": role["role"]},
                )
        in_backend(PROMOTE, self.people["administrator at Forgejo"].username)
        another = self.people["admin of another org"].caller
        site.send(another, "POST", "/orgs", {"name": f"access-by-{self.stamp}"})

        self._write(TABLE["states"]["signed-in, before"])
        self._contestants = {
            name: self._register(name)
            for name in ("bob", "carol", "waiting", "rejected", "removed")
        }
        self._invite_teammate()
        self._decide("rejected", "reject", {"reason": "Not this time."})
        for name in ("bob", "carol", "removed"):
            self._decide(name, "approve", {"confirm": True})
        self._enter_another_contest()
        for word in ("an announcement", "a closed announcement"):
            posted = self._post(self._maker, f"{self._contest}/announcements", word)
            if word == "a closed announcement":
                close = f"{self._contest}/announcements/{posted['number']}/close"
                self._send("POST", close)

    def _register(self, name: str) -> str:
        body = {"name": f"The team of {name}"}
        path = f"{self._contest}/contestants"
        return str(site.send(self.people[name].caller, "POST", path, body)["id"])

    def _invite_teammate(self) -> None:
        mate = self.people["bob's teammate"]
        invites = f"{self._contest}/contestants/mine/invites"
        body = {"username": mate.username}
        site.send(self.people["bob"].caller, "POST", invites, body)
        [invite] = mate.caller.get("/me/invites")
        site.send(mate.caller, "POST", f"/me/invites/{invite['id']}/accept", {})

    def _decide(self, name: str, decision: str, body: dict[str, Any] | None) -> None:
        contestant = f"{self._contest}/organise/contestants/{self._contestants[name]}"
        self._send("POST", f"{contestant}/{decision}", body)

    def _enter_another_contest(self) -> None:
        name = f"access-2-{self.stamp}"
        contest = f"{self._org}/contests/{name}"
        self._send("POST", f"{self._org}/contests", {"name": name})
        self._publish_task(
            contest, "elsewhere", dict.fromkeys(FILES, "elsewhere"), "Elsewhere"
        )
        now = datetime.now(UTC)
        text = dump(
            {
                "name": "Another contest",
                "start": _at(now),
                "end": _at(now + DAY),
                "state": "published",
                "visibility": "signed-in",
                "registration": {"ways": [{"signup": {"approval": "auto"}}]},
                "tasks": [{"id": "elsewhere"}],
            }
        )
        api.write_contest(self._maker, contest, text)
        person = self.people["contestant of another contest"]
        site.send(person.caller, "POST", f"{contest}/contestants", {})

    def _post(self, caller: api.Caller, path: str, word: str) -> Any:
        body = {"title": "Said", "body": self.words[word]}
        body["idempotency_key"] = uuid.uuid4().hex
        return site.send(caller, "POST", path, body)

    # From state to state

    def enter(self, state: str) -> None:
        if state == "frozen":
            self._freeze = datetime.now(UTC)
        if state == "ended":
            self._end = datetime.now(UTC)
        self._write(TABLE["states"][state])
        if state == "hidden, running":
            self._begin()
        elif state == "frozen":
            self._hand_in("bob", "bob's points under the freeze", "bob's paper")
        elif state == "released":
            task = f"{self._contest}/tasks/open"
            self._send("POST", f"{task}/results/release", {"confirm": True})
            self._send("POST", f"{self._contest}/freeze/end", {"confirm": True})
        elif state == "archived":
            time.sleep(PUBLIC_LIST_KEPT)

    def _begin(self) -> None:
        self._hand_in("bob", "bob's first points", "bob's paper")
        self._hand_in("carol", "carol's points", "carol's paper")
        self._hand_in(
            "removed", "the removed person's points", "the removed person's paper"
        )
        self._decide("removed", "remove", None)
        questions = f"{self._contest}/questions"
        asked = self._post(self.people["bob"].caller, questions, "bob's question")
        replies = f"{asked['asker']}/{asked['number']}/replies"
        path = f"{self._contest}/organise/questions/{replies}"
        body = {"body": self.words["the answer to bob"]}
        self._send("POST", path, body | {"idempotency_key": uuid.uuid4().hex})

    def _hand_in(self, name: str, number: str, word: str) -> None:
        paper = self._folder / "paper.txt"
        paper.write_text(f"0.{self.words[number]} {self.words[word]}\n")
        task, person = f"{self._contest}/tasks/open", self.people[name]
        inputs = site.uploaded(person, task, {"paper": paper})
        sent = site.submit(person, task, inputs)
        contestant = self._contestants[name]
        grading = site.graded(self._maker, task, contestant, sent, set())
        assert grading["status"] == "done", grading


def _at(moment: datetime) -> str:
    return moment.strftime(api.WHEN)

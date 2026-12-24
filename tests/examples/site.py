"""What a contest and a case both do on the site: publish workflows, turn the
formulas a person types into the trees a save takes, save tasks, let people in,
hand work in and read what it got."""

from __future__ import annotations

import base64
import copy
import hashlib
import threading
import time
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from tests.e2e import api
from tests.examples import read
from tests.examples.people import Person

TYPED_MOST = 512 * 1024
"""A larger file goes up as one dragged in does."""
LANGUAGES = {
    ".c": "c",
    ".cpp": "cpp",
    ".cs": "csharp",
    ".ipynb": "ipynb",
    ".java": "java",
    ".js": "javascript",
    ".kt": "kotlin",
    ".py": "python",
    ".R": "r",
    ".rb": "ruby",
    ".rs": "rust",
    ".ts": "typescript",
}
TIMES = ("seconds", "seconds_late")
Told = tuple[str, str]
"""A problem the site tells of: where, its keys joined by dots, and its words."""


class Refused(Exception):
    def __init__(
        self, status: int, told: list[Told], body: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(f"{status}: {told}")
        self.status = status
        self.told = told
        self.code = (body or {}).get("code")
        self._retry_at = (body or {}).get("retry_at")

    def retry_at(self) -> float:
        return datetime.fromisoformat(str(self._retry_at)).timestamp()


def taken(response: Any) -> Any:
    """What a request answers, or `Refused` with what the site says of it."""
    if response.ok:
        return response.json() if response.text() else None
    try:
        body = response.json()
    except ValueError:
        body = {"detail": response.text()[:500]}
    errors = body.get("errors")
    told = told_of(errors) if isinstance(errors, list) else []
    where = f"inputs.{body['input']}" if "input" in body else ""
    told.append((where, str(body.get("detail"))))
    raise Refused(response.status, told, body)


def told_of(errors: Iterable[Any]) -> list[Told]:
    return [(_place(each), str(each.get("message") or each)) for each in errors]


def _place(error: Mapping[str, Any]) -> str:
    if name := error.get("input"):
        return f"inputs.{name}"
    return ".".join(map(str, error.get("path") or []))


def send(caller: api.Caller, method: str, path: str, body: object) -> Any:
    fetch = caller.request.fetch
    return taken(
        fetch(api.API + path, method=method, data=body, headers=caller.headers)
    )


# Formulas


class Formulas:
    """Each line read by the site, as a page has it read while it is typed. A
    contest `speed` times faster than its own clock has every time a formula
    reads multiplied by it, since the site counts real seconds."""

    def __init__(self, organiser: api.Caller, speed: int = 1) -> None:
        self._organiser = organiser
        self._speed = speed

    def task(self, request: Any) -> Any:
        """`request` with each value a tree."""
        request = copy.deepcopy(request)
        scoring = request.get("scoring") or {}
        values = scoring.get("values") or {}
        names = dict.fromkeys(values, 1)
        groups = list(scoring.get("groups") or {})
        for name, text in values.items():
            place = {"value": name, "values": names, "groups": groups}
            values[name] = self._tree(text, "task", place)
        return request

    def contest(self, settings: Any) -> Any:
        settings = copy.deepcopy(settings)
        leaderboards = settings.get("leaderboards") or {}
        names = {
            key: dict.fromkeys(leaderboard["columns"], 1)
            for key, leaderboard in leaderboards.items()
        }
        tasks = [each["id"] for each in settings["tasks"]]
        for key, leaderboard in leaderboards.items():
            for name, text in leaderboard["columns"].items():
                place = {
                    "leaderboard": key,
                    "column": name,
                    "leaderboards": names,
                    "tasks": tasks,
                }
                tree = self._tree(text, "leaderboard", place)
                leaderboard["columns"][name] = tree
        return settings

    def _tree(self, text: Any, where: str, place: dict[str, Any]) -> Any:
        if not isinstance(text, str):
            return text
        asked = {"text": text, "where": where, where: place}
        found = send(self._organiser, "POST", "/formulas/check", asked)
        if found["tree"] is None:
            told = [str(each) for each in found["problems"]]
            at = place.get("value") or f"{place['leaderboard']}.{place['column']}"
            raise Refused(200, [(str(at), each) for each in told])
        return slowed(found["tree"], self._speed)


def slowed(tree: Any, speed: int) -> Any:
    if isinstance(tree, list):
        return [slowed(each, speed) for each in tree]
    if not isinstance(tree, dict) or speed == 1:
        return tree
    value = tree.get("value")
    timed = isinstance(value, list) and value[-1] in TIMES
    if timed or tree.get("fact") in TIMES:
        return {"block": "mul", "of": [tree, speed]}
    return {key: slowed(each, speed) for key, each in tree.items()}


# Files


def held(caller: api.Caller, place: str, folder: str = "") -> dict[str, str]:
    """The token of each file at `place` that people may write."""
    at = f"{place}/tree" + (f"?path={folder}" if folder else "")
    found: dict[str, str] = {}
    for entry in caller.get(at):
        if entry["unicon"]:
            continue
        if entry["kind"] == "directory":
            found |= held(caller, place, entry["path"])
        else:
            found[entry["path"]] = entry["token"]
    return found


def changes(
    caller: api.Caller, place: str, files: Mapping[str, Path]
) -> list[dict[str, Any]]:
    """What a save must change for `place` to hold `files` and no others."""
    tokens = held(caller, place)
    sent = [
        {
            "path": name,
            "token": tokens.get(name),
            **content_of(caller, place, name, file),
        }
        for name, file in files.items()
    ]
    gone = tokens.keys() - files.keys()
    return sent + [{"path": n, "token": tokens[n], "remove": True} for n in gone]


def content_of(caller: api.Caller, place: str, name: str, file: Path) -> dict[str, str]:
    content = file.read_bytes()
    if len(content) > TYPED_MOST:
        return {"upload": api.task_upload(caller, place, name, content)}
    try:
        return {"content": content.decode()}
    except UnicodeDecodeError:
        encoded = base64.b64encode(content).decode()
        return {"encoding": "base64", "content": encoded}


# Workflows


class Workflows:
    """Published once a run, each after those it calls, in orgs of the run's
    own, so that a site may be played on again."""

    def __init__(self, maker: api.Caller, stamp: str) -> None:
        self._maker = maker
        self._stamp = stamp
        self.alone = threading.Lock()
        self._done: set[str] = set()

    def ensure(self, use: str) -> str:
        """The name `use` has on the site, published by now."""
        with self.alone:
            self._ensure(use)
        return self.named(use)

    def named(self, use: str) -> str:
        """`judgekit/classic@v1` in the run's own org."""
        owner, slash, name = use.partition("/")
        return (
            use if owner == "unicon" or not slash else f"{owner}-{self._stamp}/{name}"
        )

    def renamed(self, request: Any) -> Any:
        """A workflow's request calling the run's own workflows."""
        steps = [step | {"use": self.named(step["use"])} for step in request["steps"]]
        return request | {"steps": steps}

    def _ensure(self, use: str) -> None:
        if use in self._done:
            return
        request = read.workflow_request(use)
        for step in request["steps"]:
            if step["use"] != "unicon/exec":
                self._ensure(step["use"])
        name, version = self.named(use).split("@")
        owner, short = name.split("/")
        make(self._maker, "/orgs", {"name": owner})
        make(self._maker, "/workflows", {"owner": owner, "name": short})
        folder = read.workflow_folder(use)
        save_draft(self._maker, f"/workflows/{name}", folder, self.renamed(request))
        made = {"version": version}
        send(self._maker, "POST", f"/workflows/{name}/versions", made)
        self._done.add(use)


def make(caller: api.Caller, path: str, body: dict[str, str]) -> None:
    """Make what `body` names, unless it is there."""
    try:
        send(caller, "POST", path, body)
    except Refused as refused:
        if refused.status != 409:
            raise


def save_draft(maker: api.Caller, path: str, folder: Path, request: Any) -> None:
    """The draft becomes `request` and the files of `folder`."""
    files = api.files_of(folder)
    files.pop(read.REQUEST)
    body = {
        "request": request,
        "token": maker.get(f"{path}/draft")["token"],
        "changes": changes(maker, path, files),
    }
    send(maker, "PUT", f"{path}/draft", body)


# Tasks


@dataclass
class Saved:
    number: int | None
    """The version it made; none when it was refused."""
    told: list[Told] = field(default_factory=list)
    when: str = "save"


def save_task(
    organiser: api.Caller, task: str, request: Any, files: Path, *, wait: bool = True
) -> Saved:
    """One save after which the task holds `request` and `files`."""
    try:
        sent = changes(organiser, task, api.files_of(files))
        saved = taken(api.send_save(organiser, task, request, sent))
    except Refused as refused:
        return Saved(None, refused.told)
    if saved.get("status") == "preparing":
        if not wait:
            return Saved(None, when="preparing")
        state = api.prepared(organiser, task)
        if state["status"] == "refused":
            told = [*told_of(state["errors"]), ("environment", str(state["reason"]))]
            return Saved(None, told, "prepare")
        saved = state["result"]
    if "errors" in saved:
        return Saved(None, told_of(saved["errors"]))
    return Saved(int(saved["number"]))


def wait_checked(organiser: api.Caller, task: str, number: int) -> None:
    """Until the version `number` has passed the checks its task sets."""
    deadline = time.monotonic() + 15 * 60
    while time.monotonic() < deadline:
        found = organiser.get(f"{task}/publications")
        mine = next(each for each in found if each["number"] == number)
        check = mine["check"]
        if check in (None, "passed"):
            return
        assert check == "checking", f"{task} version {number}: {mine}"
        time.sleep(2)
    raise AssertionError(f"{task} version {number} was not checked in time")


# Handing in


Given = Path | dict[int, Path] | str | bool


def inputs_of(
    request: Any, given: Mapping[str, Any], programs: Path
) -> dict[str, Given]:
    """What each input that asks the contestant is given, by a timeline's event
    or a case."""
    found: dict[str, Given] = {}
    more = given.get("with") or {}
    for name, value in request["inputs"].items():
        if value != "contestant" and not (
            isinstance(value, dict) and "contestant" in value
        ):
            continue
        if name in more:
            found[name] = _named(more[name], programs)
        elif name == "language":
            named = given.get("language")
            if named or "program" in given:
                found[name] = named or LANGUAGES[Path(given["program"]).suffix]
        elif "parts" in given:
            found[name] = {n: programs / each for n, each in given["parts"].items()}
        elif "program" in given:
            found[name] = programs / given["program"]
    return found


def _named(value: Any, programs: Path) -> Given:
    if isinstance(value, dict):
        return {int(n): programs / each for n, each in value.items()}
    if isinstance(value, str) and value.startswith("/"):
        return programs / value[1:]
    return value if isinstance(value, bool) else str(value)


def uploaded(
    contestant: Person,
    task: str,
    inputs: Mapping[str, Given],
    sent_as: str | None = None,
) -> dict[str, Any]:
    """The inputs as a submit names them, every file of theirs uploaded."""
    found: dict[str, Any] = {}
    for name, value in inputs.items():
        if isinstance(value, Path):
            found[name] = {
                "uploads": _files(contestant, task, name, value, None, sent_as)
            }
        elif isinstance(value, dict):
            parts = {
                str(n): {"uploads": _files(contestant, task, name, each, n, None)}
                for n, each in value.items()
            }
            found[name] = {"parts": parts}
        else:
            found[name] = {"value": value}
    return found


def _files(
    contestant: Person,
    task: str,
    name: str,
    path: Path,
    part: int | None,
    sent_as: str | None,
) -> list[str]:
    files = api.files_of(path) if path.is_dir() else {sent_as or path.name: path}
    ids = []
    for filename, file in files.items():
        content = file.read_bytes()
        body = {
            "input": name,
            "filename": filename,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if part is not None:
            body["part"] = part
        try:
            slot = send(contestant.caller, "POST", f"{task}/uploads", body)
        except Refused as refused:
            told = [(at or f"inputs.{name}", words) for at, words in refused.told]
            refused.told = told
            raise
        api.put_upload(contestant.caller, slot, content)
        send(contestant.caller, "POST", f"{task}/uploads/{slot['id']}/complete", {})
        ids.append(slot["id"])
    return ids


def submit(contestant: Person, task: str, inputs: Mapping[str, Any]) -> int:
    """Its number among the contestant's own."""
    body = {"idempotency_key": uuid.uuid4().hex, "inputs": inputs}
    return int(send(contestant.caller, "POST", f"{task}/submissions", body)["number"])


# Reading


def worked_out(request: Any) -> set[str]:
    """The values of a task that programs work out once its runs are over."""
    values = request["scoring"]["values"]
    return {name for name, text in values.items() if 'exec("' in str(text)}


def graded(
    organiser: api.Caller,
    task: str,
    contestant: str,
    number: int,
    by_program: set[str],
    seconds: float = 1800,
) -> dict[str, Any]:
    """A submission's result as organisers read it, once it has one, the values
    `by_program` too."""
    path = f"{task}/organise/submissions/{number}?contestant={contestant}"
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        grading = organiser.get(path)["grading"]
        over = grading and grading["status"] not in ("queued", "dispatched", "running")
        if over and not any(
            each["waiting"] and each["name"] in by_program
            for each in grading["run_values"]
        ):
            return dict(grading)
        time.sleep(2)
    raise AssertionError(f"submission {number} to {task} was not graded in time")

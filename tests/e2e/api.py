"""What the end-to-end tests that drive a run task through the API do the
same way.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from playwright.sync_api import APIRequestContext, APIResponse, Browser, Page
from ruamel.yaml import YAML

from tests.e2e.stack import APP, VERDICT_TIMEOUT_MS, create_account, sign_in

API = f"{APP}/api/v1"
ORIGIN = {"Origin": APP}
WHEN = "%Y-%m-%dT%H:%M:%SZ"
REQUEST_FILE = "request.yaml"
"""A workflow version's or a task's request, which Unicon builds its files from."""
DEMOS = Path(__file__).resolve().parents[2] / "examples/sample-site/workflows/judgekit"
"""The sample site's workflows to build on, which a test publishes in its own org."""
SUM = """\
inputs:
  code: {contestant: {label: Your solution}}
  language: {contestant: {label: Language, options: [python]}}
  time_limit: 2
  memory_limit: 256
runs:
  - {input: 1.in, answer: 1.ans}
scoring:
  values:
    score:
      block: div
      of:
        - {block: sum, over: {runs: all}, of: {run: [all, score]}}
        - {block: count, over: {runs: all}}
  show:
    always:
      values: [score]
      runs:
        - {of: all, fields: [verdict, score]}
"""
"""A task on the classic for the tests that go on to build it on its page."""
SUM_FILES = {"1.in": "1 2\n", "1.ans": "3\n"}


def answer(response: APIResponse, what: str) -> Any:
    assert response.ok, f"{what}: {response.status} {response.text()[:2000]}"
    return response.json() if response.text() else None


def _headers_of(request: APIRequestContext) -> dict[str, str]:
    """What a request that changes something says of itself: where it comes from
    and the user its page was opened for."""
    user = answer(request.get(f"{API}/me"), "GET /me")["user"]
    return ORIGIN | {"X-Unicon-User": str(user["id"])}


class Caller:
    """One person's requests to the API, signed in through Forgejo."""

    def __init__(self, browser: Browser, username: str) -> None:
        context = browser.new_context()
        sign_in(context.new_page(), username, create_account(username))
        self.request: APIRequestContext = context.request
        self.headers = _headers_of(self.request)

    @classmethod
    def of(cls, page: Page) -> Caller:
        """The person `page` is already signed in as."""
        caller = cls.__new__(cls)
        caller.request = page.context.request
        caller.headers = _headers_of(caller.request)
        return caller

    def get(self, path: str) -> Any:
        return answer(self.request.get(API + path), f"GET {path}")

    def send(self, method: str, path: str, body: object) -> Any:
        sent = self.request.fetch(
            API + path, method=method, data=body, headers=self.headers
        )
        return answer(sent, f"{method} {path}")


def token_of(caller: Caller, path: str) -> str | None:
    """The token a save of the file at `path` carries, none for a new one."""
    found = caller.request.get(API + path)
    return found.json().get("token") if found.ok else None


def contest_yaml(name: str, task: str, state: str) -> str:
    """A contest named `name` running now, with the one task `task`."""
    now = datetime.now(UTC)
    return (
        f"name: {name}\n"
        f"start: {(now - timedelta(minutes=1)).strftime(WHEN)}\n"
        f"end: {(now + timedelta(hours=6)).strftime(WHEN)}\n"
        f"state: {state}\nvisibility: everyone\ntasks:\n  - id: {task}\n"
    )


def write_contest(organiser: Caller, contest: str, text: str) -> None:
    path = f"{contest}/files/contest.yaml"
    token = organiser.get(path).get("token")
    organiser.send("PUT", path, {"content": text, "token": token, "confirm": True})


def save_task(
    organiser: Caller,
    task: str,
    request: str,
    files: dict[str, str],
    uploads: dict[str, str] | None = None,
) -> None:
    """Save the task's `request`, given as YAML, and every file in one save,
    its first."""
    changes: list[dict[str, Any]] = [
        {
            "path": path,
            "content": text,
            "token": token_of(organiser, f"{task}/files/{path}"),
        }
        for path, text in files.items()
    ]
    changes += [
        {
            "path": path,
            "upload": id_,
            "token": token_of(organiser, f"{task}/files/{path}"),
        }
        for path, id_ in (uploads or {}).items()
    ]
    saved = answer(send_save(organiser, task, request_of(request), changes), "a save")
    if saved.get("status") == "preparing":
        state = prepared(organiser, task)
        assert state["status"] == "ready", state.get("reason")
        saved = state["result"]
    assert saved.get("number") == 1, saved


def send_save(
    organiser: Caller, task: str, request: Any, changes: list[dict[str, Any]]
) -> APIResponse:
    """One save of the task's `request` with its file `changes`, confirmed."""
    held = organiser.get(f"{task}/request")
    body = {
        "changes": changes,
        "request": {"request": request, "token": held["token"]},
        "message": "Task",
    }
    return send_confirmed(organiser, "POST", f"{task}/save", body)


def send_confirmed(
    organiser: Caller, method: str, path: str, body: dict[str, Any]
) -> APIResponse:
    """A question that names the version it asks about, such as one about a
    self-reported column, is confirmed only by answering it."""
    body = body | {"confirm": True}
    url, headers = API + path, organiser.headers
    sent = organiser.request.fetch(url, method=method, data=body, headers=headers)
    if sent.status == 409 and sent.json().get("code") == "confirmation_required":
        body["asked"] = sent.json()["asked"]
        sent = organiser.request.fetch(url, method=method, data=body, headers=headers)
    return sent


def prepared(organiser: Caller, task: str) -> dict[str, Any]:
    """How the preparation of the packages of the task's latest save ended."""
    deadline = time.monotonic() + 16 * 60
    while (state := organiser.get(f"{task}/preparation"))["status"] == "preparing":
        assert time.monotonic() < deadline, "the packages were not prepared in time"
        time.sleep(1)
    return dict(state)


def save_draft(maker: Caller, path: str, folder: Path, uploads: dict[str, str]) -> None:
    draft = maker.get(f"{path}/draft")
    changes: list[dict[str, Any]] = [
        {
            "path": name,
            "token": token_of(maker, f"{path}/files/{name}"),
            "encoding": "utf-8",
            "content": file.read_text(encoding="utf-8"),
        }
        for name, file in files_of(folder).items()
        if name != REQUEST_FILE
    ]
    changes += [
        {
            "path": name,
            "token": token_of(maker, f"{path}/files/{name}"),
            "upload": id_,
        }
        for name, id_ in uploads.items()
    ]
    request = folder / REQUEST_FILE
    maker.send(
        "PUT",
        f"{path}/draft",
        {
            "request": request_of(request.read_text(encoding="utf-8"))
            if request.exists()
            else draft["request"],
            "token": draft["token"],
            "changes": changes,
        },
    )


def files_of(folder: Path) -> dict[str, Path]:
    return {
        file.relative_to(folder).as_posix(): file
        for file in sorted(folder.rglob("*"))
        if file.is_file() and "__pycache__" not in file.parts
    }


def publish_demo(organiser: Caller, org: str, name: str) -> str:
    """Publish the workflow `name` of `DEMOS` as `org`'s own v1; the name a
    task uses it by."""
    path = f"/workflows/{org}/{name}"
    organiser.send("POST", "/workflows", {"owner": org, "name": name})
    save_draft(organiser, path, DEMOS / name / "v1", {})
    organiser.send("POST", f"{path}/versions", {"version": "v1"})
    return f"{org}/{name}@v1"


def publish_classic(organiser: Caller, org: str) -> str:
    return publish_demo(organiser, org, "classic")


def request_of(text: str) -> Any:
    """A request written as YAML, as the JSON the editor routes take."""
    return YAML(typ="safe").load(text)


def open_once_published(organiser: Caller, contest: str, text: str) -> None:
    """Write the contest as `text` once the task's save, checked by a
    pipeline of its own, has published the task."""
    path = f"{contest}/files/contest.yaml"
    deadline = time.monotonic() + VERDICT_TIMEOUT_MS / 1000
    while True:
        token = organiser.get(path).get("token")
        body = {"content": text, "token": token, "confirm": True}
        sent = organiser.request.fetch(
            API + path, method="PUT", data=body, headers=organiser.headers
        )
        if sent.ok or "not published yet" not in sent.text():
            answer(sent, f"PUT {path}")
            return
        assert time.monotonic() < deadline, "the task's save was not published in time"
        time.sleep(3)


def contestant_rows(organiser: Caller, contest: str) -> list[dict[str, Any]]:
    listed = organiser.get(f"{contest}/organise/contestants")
    rows = (
        listed
        if isinstance(listed, list)
        else listed.get("contestants", listed.get("items", []))
    )
    return list(rows)


def let_in(organiser: Caller, contestant: Caller, contest: str) -> None:
    contestant.send("POST", f"{contest}/contestants", {})
    for row in contestant_rows(organiser, contest):
        if row.get("status") == "pending":
            organiser.send(
                "POST", f"{contest}/organise/contestants/{row['id']}/approve", {}
            )


def put_upload(caller: Caller, slot: dict[str, Any], content: bytes) -> None:
    if slot["ready"]:
        return
    url = APP + slot["url"] if slot["url"].startswith("/") else slot["url"]
    headers = {**ORIGIN, "Content-Type": "application/octet-stream"}
    sent = caller.request.fetch(url, method="PUT", data=content, headers=headers)
    assert sent.ok, (sent.status, sent.text())


def send_in_parts(caller: Caller, base: str, path: str, content: bytes) -> str:
    """Send `content` as an organiser's browser does, and wait until it is
    stored; the upload's id, for a save to name."""
    transfer = caller.send(
        "POST",
        base,
        {
            "path": path,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    )
    upload = transfer["id"]
    if transfer["status"] == "open":
        size = transfer["part_size"]
        numbers = list(range(1, -(-len(content) // size) + 1))
        urls = caller.send("POST", f"{base}/{upload}/sign", {"numbers": numbers})
        for number, url in urls.items():
            start = (int(number) - 1) * size
            part = content[start : start + size]
            sent = caller.request.fetch(url, method="PUT", data=part)
            assert sent.ok, (sent.status, sent.text())
        parts = caller.get(f"{base}/{upload}")["parts"]
        caller.send(
            "POST",
            f"{base}/{upload}/finish",
            {"parts": [{"number": p["number"], "etag": p["etag"]} for p in parts]},
        )
    deadline = time.monotonic() + 60
    state = caller.get(f"{base}/{upload}")
    while state["status"] == "finishing" and time.monotonic() < deadline:
        time.sleep(0.5)
        state = caller.get(f"{base}/{upload}")
    assert state["status"] == "stored", state
    return str(upload)


def task_upload(organiser: Caller, task: str, path: str, content: bytes) -> str:
    return send_in_parts(organiser, f"{task}/organise/part-uploads", path, content)


def submit(
    contestant: Caller,
    task: str,
    name: str,
    content: bytes,
    values: dict[str, str] | None = None,
) -> int:
    """Submit the one file `name` as the task's `code` folder; its number."""
    slot = contestant.send(
        "POST",
        f"{task}/uploads",
        {
            "input": "code",
            "filename": name,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    )
    put_upload(contestant, slot, content)
    contestant.send("POST", f"{task}/uploads/{slot['id']}/complete", {})
    made = contestant.send(
        "POST",
        f"{task}/submissions",
        {
            "idempotency_key": uuid.uuid4().hex,
            "inputs": {
                "code": {"uploads": [slot["id"]]},
                **{key: {"value": value} for key, value in (values or {}).items()},
            },
        },
    )
    return int(made["number"])


ENDED = "How it ended"
"""The title the classic and the runner's escape fixtures give a run's `ended`."""


def outcomes_of(run: dict[str, Any]) -> dict[str, str]:
    """Each outcome word a run shows, by the title its workflow gives the
    output, or its name when it gives none."""
    return {shown["title"]: shown["word"] for shown in run["outcomes"]}


UNFINISHED = ("queued", "grading", "delayed")


def graded(contestant: Caller, task: str, number: int) -> dict[str, Any]:
    deadline = time.monotonic() + VERDICT_TIMEOUT_MS / 1000
    while time.monotonic() < deadline:
        grading = contestant.get(f"{task}/submissions/{number}")["grading"]
        if grading["status"] not in UNFINISHED:
            return dict(grading)
        time.sleep(3)
    raise AssertionError(f"submission {number} was not graded in time")

"""Grade the escape fixtures (`escape/`) on the running compose stack, on a
grading machine. Each run is one attack: it must end with a word
`expected.json` gives it.

A machine's own settings decide some attacks: Docker Desktop's VM lets an
unprivileged process make a BPF map, which the grading machine's self-test
refuses. `UNICON_E2E_ESCAPE_ALLOW` adds such checks to `allowed`, comma
separated, so a run on a machine the self-test would refuse says what else
escaped. The test needs a grading machine with exec's shape, which the
stack's dev runner is not, so it is skipped unless `UNICON_E2E_ESCAPE` or
`UNICON_E2E_STANDARD` is set, besides `UNICON_E2E_URL`.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import pytest
from playwright.sync_api import Browser

from tests.e2e.api import (
    ENDED,
    Caller,
    contest_yaml,
    graded,
    let_in,
    open_once_published,
    outcomes_of,
    request_of,
    save_task,
    submit,
    write_contest,
)
from tests.e2e.stack import needs_stack
from tests.e2e.standard import ASKED

ESCAPE = Path(__file__).parent / "escape"

pytestmark = [
    needs_stack,
    pytest.mark.skipif(
        not (os.environ.get("UNICON_E2E_ESCAPE") or ASKED),
        reason="UNICON_E2E_ESCAPE says no grading machine with exec's shape is up",
    ),
]


def task_files(org: str) -> tuple[str, dict[str, str]]:
    task = ESCAPE / "task"
    files = {
        str(path.relative_to(task)): path.read_text()
        for path in sorted(task.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }
    request = files.pop("request.yaml").replace("escape-org/", f"{org}/")
    added = [
        name
        for name in os.environ.get("UNICON_E2E_ESCAPE_ALLOW", "").split(",")
        if name
    ]
    files["check/allowed"] += "".join(f"{name}\n" for name in added)
    files["statement.md"] = "# Escape\n\nEvery attack is refused.\n"
    return request, files


def test_every_attack_from_a_box_is_refused(browser: Browser) -> None:
    suffix = secrets.token_hex(3)
    org = f"esc{suffix}"
    organiser = Caller(browser, f"escorg{suffix}")
    entrant = Caller(browser, f"escent{suffix}")

    organiser.send("POST", "/orgs", {"name": org})
    contest = f"/orgs/{org}/contests/escape"
    organiser.send("POST", f"/orgs/{org}/contests", {"name": "escape"})
    organiser.send("POST", f"{contest}/tasks", {"name": "escape"})
    workflow = f"/workflows/{org}/escape"
    organiser.send("POST", "/workflows", {"owner": org, "name": "escape"})
    token = organiser.get(f"{workflow}/draft")["token"]
    request = request_of((ESCAPE / "request.yaml").read_text())
    organiser.send("PUT", f"{workflow}/draft", {"request": request, "token": token})
    organiser.send("POST", f"{workflow}/versions", {"version": "v1"})
    write_contest(organiser, contest, contest_yaml("Escape", "escape", "draft"))
    task = f"{contest}/tasks/escape"
    save_task(organiser, task, *task_files(org))
    open_once_published(
        organiser, contest, contest_yaml("Escape", "escape", "published")
    )
    let_in(organiser, entrant, contest)

    code = (ESCAPE / "escape.c").read_bytes()
    number = submit(entrant, task, "escape.c", code)
    grading = graded(entrant, task, number)

    expected = json.loads((ESCAPE / "expected.json").read_text())
    ended: dict[str, str] = {}
    for run in grading["runs"]:
        outcomes = outcomes_of(run)
        ended[Path(run["key"]["attack"]["file"]).stem] = outcomes.get(
            "verdict", outcomes[ENDED]
        )
    assert set(ended) == set(expected)
    wrong = {
        name: verdict
        for name, verdict in ended.items()
        if verdict not in expected[name]
    }
    assert wrong == {}, f"attacks not refused: {wrong}"

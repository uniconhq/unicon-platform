"""What only a Standard grading machine does: it runs one grading after another
in one container, so it clears what a grading cut off left before the next.
The other end-to-end tests run on one too (`standard.py`)."""

from __future__ import annotations

import secrets
import time
from typing import Any

import pytest
from playwright.sync_api import Browser

from tests.e2e.api import (
    SUM,
    SUM_FILES,
    Caller,
    contest_yaml,
    graded,
    let_in,
    open_once_published,
    publish_classic,
    save_task,
    submit,
    write_contest,
)
from tests.e2e.stack import SAMPLE, needs_stack
from tests.e2e.standard import Machine, needs_standard

pytestmark = [needs_stack, needs_standard]

STAYS = b"""\
import os, time
open("/tmp/left", "w").close()
if os.fork() == 0:
    os.setsid()
while True:
    time.sleep(1)
"""
IN_A_BOX = "ls /var/local/lib/isolate/*/box/tmp/left"
"""The box's own `/tmp`, on the machine."""
LEFT = """
find /sys/fs/cgroup/step -name cgroup.procs -exec cat {} + 2>/dev/null || true
grep /var/local/lib/isolate /proc/mounts || true
find /tmp -name 'exec-*'
find /run/unicon-runner/work -path '*/hostexecutor*'
"""


@pytest.fixture
def machine(grading_machine: Machine | None) -> Machine:
    assert grading_machine is not None
    return grading_machine


def test_a_grading_cut_off_by_a_restart_reaches_nothing_after_it(
    browser: Browser, machine: Machine
) -> None:
    suffix = secrets.token_hex(3)
    org = f"std{suffix}"
    organiser = Caller(browser, f"stdorg{suffix}")
    contestant = Caller(browser, f"stdent{suffix}")
    organiser.send("POST", "/orgs", {"name": org})
    contest = f"/orgs/{org}/contests/standard"
    organiser.send("POST", f"/orgs/{org}/contests", {"name": "standard"})
    organiser.send("POST", f"{contest}/tasks", {"name": "sum"})
    write_contest(organiser, contest, contest_yaml("Standard", "sum", "draft"))
    task = f"{contest}/tasks/sum"
    request = f"name: Sum\nworkflow: {publish_classic(organiser, org)}\n{SUM}"
    request = request.replace("time_limit: 2", "time_limit: 20")
    save_task(organiser, task, request, SUM_FILES | {"statement.md": "# Sum\n"})
    open_once_published(
        organiser, contest, contest_yaml("Standard", "sum", "published")
    )
    let_in(organiser, contestant, contest)

    cut_off = submit(contestant, task, "main.py", STAYS, {"language": "python"})
    deadline = time.monotonic() + 120
    while not machine.sh(f"{IN_A_BOX} 2>/dev/null || true"):
        assert time.monotonic() < deadline, "the program never started"
        time.sleep(0.5)
    machine.restart()

    # Unicon grades it again by itself, and out of time it gets no verdict.
    assert outcomes(graded(contestant, task, cut_off)) == []
    after = submit(contestant, task, "main.py", SAMPLE.encode(), {"language": "python"})
    assert outcomes(graded(contestant, task, after)) == ["accepted"]
    assert machine.sh(LEFT) == ""


def outcomes(grading: dict[str, Any]) -> list[str]:
    assert grading["status"] == "graded", grading
    return [shown["word"] for shown in grading["runs"][0]["outcomes"]]

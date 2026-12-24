"""The sample site's `classic` and `interactive`, published and graded on the
running compose stack: Unicon takes each as it stands, and its script reads
what exec gives it and writes a verdict exec takes.
"""

from __future__ import annotations

import secrets

import pytest
from playwright.sync_api import Browser

from tests.e2e.api import (
    Caller,
    contest_yaml,
    files_of,
    graded,
    let_in,
    open_once_published,
    publish_demo,
    save_task,
    submit,
    write_contest,
)
from tests.e2e.stack import needs_stack
from tests.sample_site import contests, task_folder

pytestmark = [needs_stack]

SUM = b"""\
a, b = map(int, open("/data/input").read().split())
if a == 0:
    raise SystemExit(1)
print(a + b if a < b else a - b)
"""
SUM_FILES = {
    "1.in": "1 2\n",
    "1.ans": "3 \n\n",
    "2.in": "4 3\n",
    "2.ans": "7\n",
    "3.in": "0 5\n",
    "3.ans": "5\n",
}
SUM_TASK = """\
inputs:
  code: {contestant: {label: Your solution}}
  language: python
  time_limit: 2
  memory_limit: 256
runs:
  - {input: 1.in, answer: 1.ans}
  - {input: 2.in, answer: 2.ans}
  - {input: 3.in, answer: 3.ans}
"""

GUESS = b"""\
to_judge = open("/pipes/to_judge", "w")
from_judge = open("/pipes/from_judge")
print(500, file=to_judge, flush=True)
if from_judge.readline().strip() == "lower":
    print(250, file=to_judge, flush=True)
    from_judge.readline()
    raise SystemExit(1)
"""
"""Right about 500, crashes once right about 250, and leaves when told
higher."""
GUESS_FILES = {
    path: file.read_text(encoding="utf-8")
    for path, file in files_of(task_folder(contests.SPRING, "guess-the-number")).items()
    if path.startswith("judge/")
} | {"1.in": "500\n", "2.in": "750\n", "3.in": "250\n"}
GUESS_TASK = """\
inputs:
  code: {contestant: {label: Your solution}}
  language: python
  judge: judge/
  judge_language: python
  judge_manifest: judge/program.yaml
  time_limit: 2
  memory_limit: 256
  judge_time_limit: 5
  judge_memory_limit: 256
runs:
  - {input: 1.in}
  - {input: 2.in}
  - {input: 3.in}
"""
SHOW = """\
scoring:
  show:
    always:
      runs:
        - {of: all, fields: [verdict, score]}
"""


@pytest.mark.parametrize(
    ("workflow", "task_request", "files", "program", "expected"),
    [
        pytest.param(
            "classic",
            SUM_TASK,
            SUM_FILES,
            SUM,
            [(["accepted"], ["1"]), (["wrong_answer"], ["0"]), ([], [])],
            id="classic",
        ),
        pytest.param(
            "interactive",
            GUESS_TASK,
            GUESS_FILES,
            GUESS,
            [
                (["accepted"], ["1"]),
                (["wrong_answer"], ["0"]),
                (["runtime_error"], ["0"]),
            ],
            id="interactive",
        ),
    ],
)
def test_a_demo_workflow_judges_each_run(
    browser: Browser,
    workflow: str,
    task_request: str,
    files: dict[str, str],
    program: bytes,
    expected: list[tuple[list[str], list[str]]],
) -> None:
    suffix = secrets.token_hex(3)
    org = f"demo{suffix}"
    organiser = Caller(browser, f"demoorg{suffix}")
    contestant = Caller(browser, f"demoent{suffix}")

    organiser.send("POST", "/orgs", {"name": org})
    contest = f"/orgs/{org}/contests/demo"
    organiser.send("POST", f"/orgs/{org}/contests", {"name": "demo"})
    organiser.send("POST", f"{contest}/tasks", {"name": "task"})
    write_contest(organiser, contest, contest_yaml("Demo", "task", "draft"))
    task = f"{contest}/tasks/task"
    request = f"name: Task\nworkflow: {publish_demo(organiser, org, workflow)}\n"
    save_task(
        organiser,
        task,
        request + task_request + SHOW,
        files | {"statement.md": "# Task\n"},
    )
    open_once_published(organiser, contest, contest_yaml("Demo", "task", "published"))
    let_in(organiser, contestant, contest)

    grading = graded(contestant, task, submit(contestant, task, "main.py", program))

    assert grading["status"] == "graded", grading
    found = [
        (
            [shown["word"] for shown in run["outcomes"]],
            [item["number"] for item in run["reports"]],
        )
        for run in sorted(grading["runs"], key=lambda run: run["place"])
    ]
    assert found == expected, grading

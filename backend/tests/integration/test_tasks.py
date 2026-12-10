"""Making a task in a contest makes it with its starter files before the
request answers, and the contest lists it. A new task's head is a draft with
nothing wrong and no publication; a task in a contest that is not there is
not found. An observer of the contest reads its tasks in its order, each with
its letter, where it stands and its timeline from its entry, a failed save's
errors included, and settings that do not read are told with their errors;
and an observer of a task reads the form of the workflow it names, or why
there is none, and whether the task has a graded submission; and a
refused publication lists each check that refused it.
"""

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from forge.api import publications
from forge.api.types import PublicationId, VersionId
from forge.testing import FakeForge, Setup

from tests.integration.conftest import CONTEST, ORG, ORIGIN, TASK, publish, read, sign_in

STANDINGS = f"{CONTEST}/organise/tasks"
FORM = f"{TASK}/workflow-form"


async def test_a_task_is_made_and_listed(
    client: httpx.AsyncClient, acme: FakeForge, held_setup: Setup
) -> None:
    await sign_in(client, acme)
    await client.post(f"{ORG}/contests", json={"name": "spring"}, headers=ORIGIN)

    made = await client.post(
        f"{CONTEST}/tasks", json={"name": "sum", "title": "Sum of Two"}, headers=ORIGIN
    )

    assert made.status_code == 201
    assert made.json() == {"name": "sum"}
    assert (await client.get(f"{CONTEST}/tasks")).json() == [{"name": "sum", "may_manage": True}]
    assert (await read(client, f"{TASK}/request"))["request"]["name"] == "Sum of Two"


async def test_a_new_task_is_an_unsaved_draft_with_nothing_wrong(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    state = await client.get(TASK)

    assert state.status_code == 200
    body = state.json()
    assert (body["latest"], body["draft"], body["errors"]) == (None, True, [])
    assert (body["statement_written"], body["head_statement_written"]) == (False, False)
    assert body["head"]
    assert (await client.get(f"{TASK}/publications")).json() == []


async def test_a_tasks_state_says_what_the_caller_may_do_and_what_a_picture_may_be(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    body = (await client.get(TASK)).json()

    # ada is the org's admin.
    assert body["may"] == {
        "manage": True,
        "edit_admin_settings": True,
        "locked_keys": [],
        "see_people": True,
        "manage_people": True,
        "give_admin": True,
    }
    assert body["pictures"] == {
        "most": 10 * 1024 * 1024,
        "endings": ["apng", "avif", "bmp", "gif", "ico", "jpeg", "jpg", "png", "svg", "webp"],
    }


async def test_a_task_in_a_contest_that_is_not_there_is_not_found(
    client: httpx.AsyncClient, acme: FakeForge
) -> None:
    await sign_in(client, acme)

    refused = await client.post(
        f"{ORG}/contests/autumn/tasks", json={"name": "sum"}, headers=ORIGIN
    )

    assert refused.status_code == 404
    assert refused.json()["code"] == "not_found"


async def test_the_contests_tasks_stand_with_their_publication_and_timeline(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    unsaved = await client.get(STANDINGS)
    await publish(client)
    published = await client.get(STANDINGS)

    assert unsaved.status_code == 200, unsaved.text
    (row,) = unsaved.json()
    assert (row["task"], row["label"]) == ({"name": "sum"}, "A")
    assert (row["state"]["latest"], row["state"]["draft"], row["state"]["errors"]) == (
        None,
        True,
        [],
    )
    assert row["timeline"] == {
        "release_at": "2026-10-03T12:00:00Z",
        "due": None,
        "closes": "2026-10-03T17:00:00Z",
    }
    (row,) = published.json()
    assert (row["state"]["latest"]["number"], row["state"]["draft"]) == (1, False)
    assert row["state"]["statement_written"] is True


async def test_a_tasks_entry_sets_its_timeline_and_a_failed_save_shows_its_errors(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    await publish(client)
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    entry = "  - id: sum\n    due: 2026-10-03T16:00:00Z\n"
    written = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={
            "content": settings["content"].replace("  - id: sum\n", entry),
            "token": settings["token"],
        },
        headers=ORIGIN,
    )
    task = await read(client, f"{TASK}/request")
    task["request"]["runs"][0]["answer"] = "tests/2.ans"
    broken = await client.post(
        f"{TASK}/save",
        json={"request": {"request": task["request"], "token": task["token"]}},
        headers=ORIGIN,
    )

    (row,) = (await client.get(STANDINGS)).json()

    assert written.status_code == 200, written.text
    assert broken.json()["errors"], broken.text
    assert row["timeline"] == {
        "release_at": "2026-10-03T12:00:00Z",
        "due": "2026-10-03T16:00:00Z",
        "closes": "2026-10-03T17:00:00Z",
    }
    assert (row["state"]["latest"]["number"], row["state"]["draft"]) == (1, True)
    assert row["state"]["errors"] == broken.json()["errors"]


async def test_settings_that_do_not_read_are_told_with_their_errors(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    [settings] = [repo for repo in sum_task.state.repos.values() if "contest.yaml" in repo.files]
    settings.files["contest.yaml"] = b"name: Spring\nstart: soon\n"

    refused = await client.get(STANDINGS)

    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_definition")
    assert refused.json()["detail"].startswith("There are 4 problems with the contest's settings.")
    assert ["start"] in [error["path"] for error in refused.json()["errors"]]


async def test_the_workflow_form_gives_the_inputs_of_the_workflow_the_task_names(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    form = await client.get(FORM)

    assert form.status_code == 200, form.text
    body = form.json()
    assert (body["workflow"], body["problem"]) == ("unicon/classic@v6", None)
    assert [(found["id"], found["type"]) for found in body["inputs"]] == [
        ("code", "folder"),
        ("language", "enum"),
        ("input", "file"),
        ("answer", "file"),
        ("time_limit", "number"),
        ("memory_limit", "number"),
    ]
    language = body["inputs"][1]
    assert language["optional"] is False
    assert language["options"] == [
        {"id": "c", "name": "C"},
        {"id": "cpp", "name": "C++"},
        {"id": "java", "name": "Java"},
        {"id": "kotlin", "name": "Kotlin"},
        {"id": "python", "name": "Python"},
        {"id": "javascript", "name": "JavaScript"},
        {"id": "typescript", "name": "TypeScript"},
        {"id": "csharp", "name": "C#"},
        {"id": "rust", "name": "Rust"},
        {"id": "r", "name": "R"},
        {"id": "ruby", "name": "Ruby"},
    ]
    time_limit = body["inputs"][4]
    assert (time_limit["title"], time_limit["unit"]) == ("Time limit", "seconds")
    assert sorted(body) == [
        "inputs",
        "limits",
        "newer",
        "problem",
        "text_values",
        "value_words",
        "workflow",
        "yanked",
    ]
    assert body["text_values"] == []
    assert body["value_words"] == {}


async def test_the_workflow_form_gives_the_words_of_a_value_reading_an_outcome(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    task = await read(client, f"{TASK}/request")
    first = {"block": "first", "from": {"runs": "all"}}
    task["request"]["scoring"]["values"]["first_verdict"] = {"run": [first, "verdict"]}
    saved = await client.post(
        f"{TASK}/save",
        json={"request": {"request": task["request"], "token": task["token"]}},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text

    form = (await client.get(FORM)).json()

    assert form["text_values"] == ["first_verdict"]
    assert form["value_words"] == {"first_verdict": ["accepted", "wrong_answer"]}


async def test_a_task_naming_no_workflow_gets_a_form_saying_why(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    task = await read(client, f"{TASK}/request")
    del task["request"]["workflow"]
    saved = await client.post(
        f"{TASK}/save",
        json={"request": {"request": task["request"], "token": task["token"]}},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text

    form = await client.get(FORM)

    assert form.status_code == 200, form.text
    assert (form.json()["workflow"], form.json()["inputs"]) == (None, [])
    assert form.json()["problem"]


async def test_a_contestant_reads_neither_the_standings_nor_the_form(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    for refused in (await client.get(STANDINGS), await client.get(FORM)):
        assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")


async def test_a_refused_publication_lists_each_check_that_refused_it(
    client: httpx.AsyncClient, sum_task: FakeForge, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = (
        publications.CheckRun(
            "r4",
            {"input": "tests/4.in"},
            None,
            {"time_ms": 12},
            {"verdict": {"word": "wrong_answer", "colour": "red"}},
        ),
        publications.CheckRun("r5", {"input": "tests/5.in"}, "system_error", {}, {}),
    )
    failed = publications.FailedCheck(
        index=1,
        failing=("verdict is wrong_answer, not accepted.", "total is 40, not 100."),
        runs=runs,
        steps={"solution": "finished"},
        values={},
        error=None,
    )
    refused = publications.Publication(
        id=PublicationId("acme/spring/sum#2"),
        number=2,
        version=VersionId("c" * 40),
        grading_changed=False,
        changes=(),
        at=datetime(2026, 9, 26, 12, 0, tzinfo=UTC),
        check="refused",
        failed_checks=(failed,),
    )

    async def listed(organiser: Any, task: str) -> tuple[publications.Publication, ...]:
        return (refused,)

    monkeypatch.setattr(publications, "list_publications", listed)

    [answer] = (await client.get(f"{TASK}/publications")).json()

    assert answer["check"] == "refused"
    assert answer["failed_checks"] == [
        {
            "index": 1,
            "failing": ["verdict is wrong_answer, not accepted.", "total is 40, not 100."],
            "runs": [
                {
                    "id": "r4",
                    "key": {"input": "tests/4.in"},
                    "state": None,
                    "reports": {"time_ms": "12"},
                    "outcomes": {"verdict": {"word": "wrong_answer", "colour": "red"}},
                },
                {
                    "id": "r5",
                    "key": {"input": "tests/5.in"},
                    "state": "system_error",
                    "reports": {},
                    "outcomes": {},
                },
            ],
            "steps": {"solution": "finished"},
            "values": {},
            "error": None,
        }
    ]

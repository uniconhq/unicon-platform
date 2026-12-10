"""The save, which is how a task is published, through the routes: the whole
organiser path from an org through the poller to a publication number; a
save of the statement that does not change how the task grades; a save
that does not check, kept as a draft with its errors, which the task then
shows; the refusals, `task.yaml` written as a file, a manager's change to an
admin-only file and a grading change while the contest runs, which the same
save confirmed publishes; a change kept as a draft and published by an
empty confirmed save; a stale token answered as a conflict; and a removal,
a path with its token and `remove`, which takes a test's files out with its
run or replaces them by files of other names, is checked as any other
state, and is refused as an edit is.
"""

import re
import uuid
from typing import Any

import httpx
import pytest
import yaml
from forge.api.types import Role
from forge.testing import FakeForge, Setup, classic_task, request_text, seed_classic

from tests.integration.conftest import (
    CONTEST,
    ORG,
    ORIGIN,
    SUM,
    TASK,
    prepared,
    publish,
    read,
    run_contest,
    run_pipelines,
    sign_in,
    sign_in_as,
)

MISSING = [
    {
        "path": ["runs", 0, "answer"],
        "message": "The task has no file tests/2.ans. Add it, or give another file.",
    }
]


SOLUTION = "The inputs of the step solution changed."
"""What a save changing the task's time limit changes in how it grades."""
EFFECT = ("results_change", "summary", "runs_again", "scores", "reading")
"""What a save does, as the question before it and the answer after give it."""


def _change(path: str, content: str, token: str | None) -> dict[str, Any]:
    return {"path": path, "encoding": "utf-8", "content": content, "token": token}


async def _save(
    client: httpx.AsyncClient, *changes: dict[str, Any], **options: Any
) -> httpx.Response:
    response = await client.post(
        f"{TASK}/save", json={"changes": list(changes), **options}, headers=ORIGIN
    )
    return await prepared(client, response)


async def _edit(client: httpx.AsyncClient, path: str, old: str, new: str) -> dict[str, Any]:
    """The file as read, with `old` replaced by `new`, as an editor sends it."""
    file = await read(client, f"{TASK}/files/{path}")
    assert old in file["content"]
    return _change(path, file["content"].replace(old, new), file["token"])


async def _request(client: httpx.AsyncClient, old: str, new: str) -> dict[str, Any]:
    """The task request as read, its YAML text with `old` replaced by `new`."""
    read_back = await read(client, f"{TASK}/request")
    text = request_text(read_back["request"]).decode()
    assert old in text
    return {
        "request": yaml.safe_load(text.replace(old, new)),
        "token": read_back["token"],
    }


async def test_the_organiser_path_from_an_org_to_a_publication(
    client: httpx.AsyncClient, forge: FakeForge, held_setup: Setup
) -> None:
    await seed_classic(forge)
    await sign_in(client, forge)
    assert (await client.post("/api/v1/orgs", json={"name": "acme"}, headers=ORIGIN)).is_success
    await client.post(f"{ORG}/contests", json={"name": "spring"}, headers=ORIGIN)
    await client.post(f"{CONTEST}/tasks", json={"name": "sum"}, headers=ORIGIN)
    request, files = classic_task("sum")
    token = (await read(client, f"{TASK}/request"))["token"]

    written = await client.post(
        f"{TASK}/save",
        json={
            "request": {"request": yaml.safe_load(request_text(request)), "token": token},
            "changes": [_change(path, files[path].decode(), None) for path in ("1.in", "1.ans")],
        },
        headers=ORIGIN,
    )

    assert written.status_code == 200, written.text
    assert written.json()["status"] == "preparing"
    written = await prepared(client, written)
    first = written.json()
    assert (first["number"], first["grading_changed"]) == (1, False)
    assert first["effect"]["scores"] == ["No score changes."]

    statement = await _save(client, await _edit(client, "statement.md", "Write", "Add. Write"))
    assert (statement.json()["number"], statement.json()["grading_changed"]) == (2, False)

    broken = await _save(
        client, request=await _request(client, "answer: 1.ans", "answer: tests/2.ans")
    )
    assert broken.status_code == 200
    draft = broken.json()
    assert (draft["errors"], draft["held_back"]) == (MISSING, [])

    state = (await client.get(TASK)).json()
    assert (state["head"], state["draft"], state["errors"]) == (draft["version"], True, MISSING)
    assert state["latest"]["number"] == 2
    published = (await client.get(f"{TASK}/publications")).json()
    assert [(entry["number"], entry["grading_changed"]) for entry in published] == [
        (1, False),
        (2, False),
    ]
    # The forge's id for a publication is built from keys, which stay home.
    assert all("id" not in entry for entry in published)


async def test_a_decimal_in_the_request_reads_back_as_a_number_and_stays_one(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    half = await _request(client, "time_limit: 2", "time_limit: 1.5")
    assert (await _save(client, request=half, keep_as_draft=True)).status_code == 200
    first = await read(client, f"{TASK}/request")
    assert first["request"]["inputs"]["time_limit"] == 1.5

    again = {"request": first["request"], "token": first["token"]}
    assert (await _save(client, request=again, keep_as_draft=True)).status_code == 200
    assert (await read(client, f"{TASK}/request"))["request"]["inputs"]["time_limit"] == 1.5


async def test_task_yaml_written_as_a_file_is_refused_naming_the_path(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    refused = await _save(client, await _edit(client, "task.yaml", "sum", "Sum"))

    assert refused.status_code == 403
    assert refused.json()["code"] == "reserved_path"
    assert refused.json()["paths"] == ["task.yaml"]
    assert sum_task.calls_to("save_files") == []


async def test_a_file_where_the_ci_reads_workflows_is_refused(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    refused = await _save(client, _change(".forgejo/workflows/run.yml", "on: push\n", None))

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_path"
    assert sum_task.calls_to("save_files") == []


async def test_a_managers_change_to_the_statement_is_refused(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    await sum_task.orgs.grant_role(8, SUM, Role.MANAGER)
    await sign_in_as(client, sum_task, 8)

    refused = await _save(client, await _edit(client, "statement.md", "Write", "Mine. Write"))

    assert refused.status_code == 403
    assert refused.json()["code"] == "admin_only"
    assert refused.json()["keys"] == ["statement.md"]


@pytest.fixture
async def running(client: httpx.AsyncClient, sum_task: FakeForge) -> FakeForge:
    """The task published once, in a contest running around the fake clock."""
    await run_contest(client)
    await publish(client)
    return sum_task


async def test_a_grading_change_while_the_contest_runs_asks_first(
    client: httpx.AsyncClient, running: FakeForge
) -> None:
    faster = await _request(client, "time_limit: 2", "time_limit: 1")

    asked = await _save(client, request=faster)

    assert asked.status_code == 409
    assert asked.json()["code"] == "confirmation_required"
    assert asked.json()["changes"] == [SOLUTION]
    assert asked.json()["regrades"] == 0
    assert {key: asked.json()[key] for key in EFFECT} == {
        "results_change": False,
        "summary": "Nobody's result changes.",
        "runs_again": [
            "No submission runs again: there are none yet.",
            SOLUTION,
        ],
        "scores": ["No score changes."],
        "reading": ["Nothing entrants read changes."],
    }
    assert len((await client.get(f"{TASK}/publications")).json()) == 1

    confirmed = await _save(client, request=faster, confirm=True, asked=asked.json()["asked"])

    assert confirmed.status_code == 200
    assert (confirmed.json()["number"], confirmed.json()["grading_changed"]) == (2, True)
    assert confirmed.json()["changes"] == [SOLUTION]
    assert confirmed.json()["effect"] == {key: asked.json()[key] for key in EFFECT}


async def test_a_confirmation_asked_about_another_head_is_asked_again(
    client: httpx.AsyncClient, running: FakeForge
) -> None:
    statement = await _edit(client, "statement.md", "Add", "Now add")
    asked = await _save(client, statement)
    faster = await _request(client, "time_limit: 2", "time_limit: 1")
    assert (await _save(client, request=faster, keep_as_draft=True)).status_code == 200

    again = await _save(client, statement, confirm=True, asked=asked.json()["asked"])

    assert again.status_code == 409
    assert again.json()["changes"] == [SOLUTION]
    confirmed = await _save(client, statement, confirm=True, asked=again.json()["asked"])
    assert (confirmed.status_code, confirmed.json()["grading_changed"]) == (200, True)


async def _written_as_asked(
    client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]
) -> httpx.Response:
    """The write sent once, asked about while the contest runs, then sent
    again with the confirmation and what it was asked about."""
    asked = await client.request(method, url, json=body, headers=ORIGIN)
    assert (asked.status_code, asked.json()["code"]) == (409, "confirmation_required")
    confirmed = {**body, "confirm": True, "asked": asked.json()["asked"]}
    return await client.request(method, url, json=confirmed, headers=ORIGIN)


async def test_a_file_written_while_the_contest_runs_asks_and_is_confirmed(
    client: httpx.AsyncClient, running: FakeForge
) -> None:
    statement = await read(client, f"{TASK}/files/statement.md")

    written = await _written_as_asked(
        client,
        "PUT",
        f"{TASK}/files/statement.md",
        {"encoding": "utf-8", "content": "Now add.\n", "token": statement["token"]},
    )
    assert (written.status_code, written.json()["number"]) == (200, 2), written.text


async def test_a_change_to_the_statement_or_what_is_shown_while_the_contest_runs_asks_first(
    client: httpx.AsyncClient, running: FakeForge
) -> None:
    statement = await _edit(client, "statement.md", "Add", "Now add")

    asked = await _save(client, statement)

    assert asked.status_code == 409
    assert (asked.json()["changes"], asked.json()["reading"]) == (
        [],
        ["The statement changes."],
    )
    assert asked.json()["runs_again"] == [
        "No submission runs again: what runs, and how, is the same."
    ]
    shown = await _request(client, STARTER_RUNS, f"{STARTER_RUNS}{SHOWN}")
    assert (await _save(client, request=shown)).json()["reading"] == [
        "Entrants now read input of all after the deadline.",
        "Entrants now read answer of all after the deadline.",
    ]
    # Saved as the latest publication holds it, nothing new: no question.
    same = await _request(client, STARTER_RUNS, STARTER_RUNS)
    assert (await _save(client, request=same)).status_code == 200


async def test_a_change_kept_as_a_draft_is_published_by_an_empty_confirmed_save(
    client: httpx.AsyncClient, running: FakeForge
) -> None:
    faster = await _request(client, "time_limit: 2", "time_limit: 1")

    kept = await _save(client, request=faster, keep_as_draft=True)

    assert kept.json() == {
        "version": kept.json()["version"],
        "errors": [],
        "held_back": [SOLUTION],
    }
    assert (await client.get(TASK)).json()["draft"] is True

    published = await _save(client, confirm=True)

    assert published.json()["number"] == 2
    assert (await client.get(TASK)).json()["draft"] is False


async def test_a_task_restored_to_an_older_version_asks_first_and_publishes_it_again(
    client: httpx.AsyncClient, running: FakeForge
) -> None:
    before = (await client.get(TASK)).json()["head"]
    faster = await _save(
        client, request=await _request(client, "time_limit: 2", "time_limit: 1"), confirm=True
    )
    assert faster.json()["number"] == 2
    await run_pipelines(client, pipelines=("save",))

    asked = await client.post(f"{TASK}/restore", json={"version": before}, headers=ORIGIN)
    assert (asked.status_code, asked.json()["code"]) == (409, "confirmation_required")
    restored = await prepared(
        client,
        await client.post(
            f"{TASK}/restore",
            json={"version": before, "confirm": True, "asked": asked.json()["asked"]},
            headers=ORIGIN,
        ),
    )

    assert restored.status_code == 200, restored.text
    assert restored.json()["number"] == 3
    request = (await read(client, f"{TASK}/request"))["request"]
    assert "time_limit: 2" in request_text(request).decode()
    unknown = await client.post(f"{TASK}/restore", json={"version": "0" * 40}, headers=ORIGIN)
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")


async def test_a_save_with_a_stale_token_is_a_conflict(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    edit = await _edit(client, "statement.md", "Write", "One. Write")
    await _save(client, edit)

    stale = await _save(client, {**edit, "content": "Two.\n"})

    assert stale.status_code == 409
    assert stale.json()["code"] == "conflict"


def _removal(path: str, token: str | None) -> dict[str, Any]:
    return {"path": path, "token": token, "remove": True}


async def _token(client: httpx.AsyncClient, path: str) -> str:
    token: str = (await read(client, f"{TASK}/files/{path}"))["token"]
    return token


STARTER_RUNS = "      runs:\n      - of: all\n        fields:\n        - verdict\n        - score\n"
"""The starter's run entry, the last lines of its `show`."""
SHOWN = (
    "    after_deadline:\n      runs:\n        - of: all\n          fields:\n"
    "            - input\n            - answer\n"
)
"""The starter's `show` with each run's input and answer shown once the task
closes."""
RUNS = "runs:\n- input: 1.in\n  answer: 1.ans\n"
SECOND = "- input: tests/2.in\n  answer: tests/2.ans\n"
"""The starter's one run, as its `runs` lists it."""


async def test_a_save_removes_a_test_and_its_publication_names_the_removal(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    await publish(client)
    added = await _save(
        client,
        _change("tests/2.in", "1 1\n", None),
        _change("tests/2.ans", "2\n", None),
        request=await _request(client, RUNS, f"{RUNS}{SECOND}"),
    )
    assert added.json()["number"] == 2, added.text
    # #625: the publication takes over once its save's steps are run.
    await run_pipelines(client, pipelines=("save",))

    removed = await _save(
        client,
        _removal("tests/2.in", await _token(client, "tests/2.in")),
        _removal("tests/2.ans", await _token(client, "tests/2.ans")),
        request=await _request(client, SECOND, ""),
    )

    assert removed.status_code == 200, removed.text
    assert (removed.json()["number"], removed.json()["grading_changed"]) == (3, True)
    run, *files = removed.json()["changes"]
    assert re.fullmatch(r"The run [0-9a-f]{12} was removed\.", run)
    assert files == ["The file tests/2.ans was removed.", "The file tests/2.in was removed."]
    gone = await client.get(f"{TASK}/files/tests/2.in")
    assert gone.status_code == 404


async def test_a_test_is_replaced_by_one_with_other_file_names(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    await publish(client)

    replaced = await _save(
        client,
        _removal("1.in", await _token(client, "1.in")),
        _removal("1.ans", await _token(client, "1.ans")),
        _change("tests/1.txt", "4 5\n", None),
        _change("tests/1.out", "9\n", None),
        request=await _request(
            client, RUNS, "runs:\n- {input: tests/1.txt, answer: tests/1.out}\n"
        ),
    )

    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["number"] == 2


async def test_removing_every_run_keeps_the_save_as_a_draft(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    await publish(client)

    kept = await _save(
        client,
        _removal("1.in", await _token(client, "1.in")),
        _removal("1.ans", await _token(client, "1.ans")),
        request=await _request(client, RUNS, "runs: []\n"),
    )

    assert kept.status_code == 200, kept.text
    assert [error["path"] for error in kept.json()["errors"]] == [
        ["inputs", "input"],
        ["inputs", "answer"],
    ]
    assert len((await client.get(f"{TASK}/publications")).json()) == 1


async def test_a_removal_with_a_stale_token_is_a_conflict(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    await _save(client, _change("public/hint.txt", "One.\n", None))
    stale = _removal("public/hint.txt", await _token(client, "public/hint.txt"))
    await _save(client, await _edit(client, "public/hint.txt", "One.", "Two."))

    refused = await _save(client, stale)

    assert refused.status_code == 409
    assert refused.json()["code"] == "conflict"
    assert (await read(client, f"{TASK}/files/public/hint.txt"))["content"] == "Two.\n"


async def test_a_managers_removal_of_the_statement_is_refused(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    token = await _token(client, "statement.md")
    await sum_task.orgs.grant_role(8, SUM, Role.MANAGER)
    await sign_in_as(client, sum_task, 8)

    refused = await _save(client, _removal("statement.md", token))

    assert refused.status_code == 403
    assert (refused.json()["code"], refused.json()["keys"]) == ("admin_only", ["statement.md"])


@pytest.mark.parametrize(
    "change",
    [
        {"path": "public/a.txt", "token": None, "remove": True},
        {"path": "public/a.txt", "token": "abc", "remove": True, "content": "x"},
        {"path": "public/a.txt", "token": "abc", "remove": True, "upload": str(uuid.uuid4())},
        {"path": "public/a.txt", "token": "abc"},
    ],
    ids=["no-token", "with-content", "with-upload", "nothing"],
)
async def test_a_removal_is_a_path_and_its_token_and_nothing_else(
    client: httpx.AsyncClient, sum_task: FakeForge, change: dict[str, Any]
) -> None:
    refused = await _save(client, change)

    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_error"
    assert sum_task.calls_to("save_files") == []


async def test_a_path_named_twice_in_one_save_is_a_validation_error(
    client: httpx.AsyncClient, sum_task: FakeForge
) -> None:
    refused = await _save(
        client, _change("notes.md", "one", None), _change("notes.md", "two", None)
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_error"

"""A grading's run, read once it ended, leaves the result its contestant
then reads, each run with only the fields its entry in `show` names. A run that
failed on the platform's side is delayed to its contestant and a system error
to the organisers.
"""

import hashlib
import hmac
import json
from typing import Any

import httpx

from tests.http.integration.conftest import (
    COMPILE_LOG,
    MACHINES,
    ORIGIN,
    SOLUTION_LOG,
    TASK,
    edit_task,
    end_run,
    run_pipelines,
    sign_in_as,
    upload,
    written_by,
)
from unicon.services.events import EVENTS_PATH
from unicon.testing import FakeAdapters

SOURCE = b"print(sum(map(int, input().split())))\n"
STARTER_RUN = "1704e1d77872"
"""The id of the starter's one run, a hash of its key."""
STARTER_RUNS = "      runs:\n      - of: all\n        fields:\n        - verdict\n        - score\n"
"""The starter's run entry: each run's verdict and score, and nothing else
of it."""
EVERY_FIELD = (
    "      outputs: [compiled, log]\n"
    "      runs:\n"
    "        - {of: all, fields: [verdict, ended, score, time_ms, memory_kb]}\n"
)
"""`compiled`, the compile log and every field of each run's result the
classic workflow gives, as soon as a grading ends."""


async def _showing_every_field(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    """acme/spring/sum showing `EVERY_FIELD`, saved by ada, with carol
    signed in again."""
    await sign_in_as(client, fake, 7)
    await edit_task(client, STARTER_RUNS, EVERY_FIELD)
    await sign_in_as(client, fake, 20)


async def _organised(client: httpx.AsyncClient, contestant: str) -> dict[str, Any]:
    """carol's first submission's grading as an organiser reads it."""
    read = await client.get(f"{TASK}/organise/submissions/1", params={"contestant": contestant})
    assert read.status_code == 200, read.text
    grading: dict[str, Any] = read.json()["grading"]
    return grading


async def _submitted(client: httpx.AsyncClient, fake: FakeAdapters, source: bytes = SOURCE) -> str:
    """carol's first submission of acme/spring/sum, of `source`; its
    grading's id."""
    made = await upload(client, fake, source)
    submitted = await client.post(
        f"{TASK}/submissions",
        json={
            "idempotency_key": "key-0001-aaaa",
            "inputs": {
                "code": {"uploads": [made["id"]]},
                "language": {"value": "python"},
            },
        },
        headers=ORIGIN,
    )
    assert submitted.status_code == 201, submitted.text
    await MACHINES[client].setup.settle()
    grading: str = submitted.json()["grading"]["id"]
    return grading


async def test_a_run_reported_leaves_the_result_the_contestant_reads(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _showing_every_field(client, entered)
    grading = await _submitted(client, entered)

    await run_pipelines(client)
    detail = await client.get(f"{TASK}/submissions/1")
    listed = await client.get(f"{TASK}/submissions")

    result = detail.json()["grading"]
    assert (result["id"], result["status"], result["compiled"]) == (grading, "graded", 1)
    [run] = result["runs"]
    assert (run["group"], run["place"], run["id"], run["state"]) == ("all", 1, None, None)
    assert {report["title"]: report for report in run["reports"]} == {
        "score": {"title": "score", "unit": None, "number": "1"},
        "Run time": {"title": "Run time", "unit": "ms", "number": "12"},
        "Memory used": {"title": "Memory used", "unit": "KB", "number": "2048"},
    }
    # An outcome is shown at once, its word in the colour its workflow lists.
    assert run["outcomes"] == [
        {"word": "finished", "colour": "green", "title": "How it ended"},
        {"word": "accepted", "colour": "green", "title": "verdict"},
    ]
    assert run["texts"] == {}
    # A text is fetched by where it is shown, never by the output holding it.
    assert result["once"]["texts"] == {"log": {"output": None, "name": None}}
    log = await client.get(f"{TASK}/submissions/1/text", params={"name": "log"})
    assert (log.status_code, log.text) == (200, SOLUTION_LOG)
    [score] = result["run_values"]
    assert (score["name"], score["number"], score["waiting"]) == ("score", "1", False)
    assert listed.json() == [detail.json()]


async def test_a_run_shows_only_the_fields_its_entry_names(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    # An entry names its fields, so the starter's shows each run's
    # verdict and score and none of the other numbers its workflow gives,
    # and `compiled` only once `outputs` lists it.
    grading = await _submitted(client, entered)

    await run_pipelines(client)
    result = (await client.get(f"{TASK}/submissions/1")).json()["grading"]

    assert (result["id"], result["status"], result["compiled"]) == (grading, "graded", None)
    [run] = result["runs"]
    assert (run["reports"], run["outcomes"], run["texts"]) == (
        [{"title": "score", "unit": None, "number": "1"}],
        [{"word": "accepted", "colour": "green", "title": "verdict"}],
        {},
    )
    assert result["once"] == {"reports": {}, "outcomes": {}, "texts": {}}


async def test_the_log_told_once_is_the_solutions(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submitted(client, entered)

    await run_pipelines(client)
    await sign_in_as(client, entered, 7)
    [entry] = (await client.get(f"{TASK}/gradings")).json()
    organised = await _organised(client, entry["by"]["contestant"])

    assert organised["facts"]["compiled"] == "1"
    log = organised["once"]["texts"]["log"]
    read = await client.get(
        f"{TASK}/organise/submissions/1/texts/{log['output']}/{log['name']}",
        params={"contestant": entry["by"]["contestant"]},
    )
    assert (read.status_code, read.text) == (200, SOLUTION_LOG)


async def test_a_source_that_does_not_compile_ends_every_run_with_nothing_run(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _showing_every_field(client, entered)
    grading = await _submitted(client, entered)

    await run_pipelines(client, verdict="compile_error")
    result = (await client.get(f"{TASK}/submissions/1")).json()["grading"]
    await sign_in_as(client, entered, 7)
    [entry] = (await client.get(f"{TASK}/gradings")).json()
    organised = await _organised(client, entry["by"]["contestant"])

    assert (result["id"], result["status"], result["compiled"]) == (grading, "graded", 0)
    [run] = result["runs"]
    # Nothing ran, so no run tells how it ended.
    assert (run["reports"], run["outcomes"], run["texts"]) == ([], [], {})
    assert organised["facts"]["compiled"] == "0"
    log = organised["once"]["texts"]["log"]
    read = await client.get(
        f"{TASK}/organise/submissions/1/texts/{log['output']}/{log['name']}",
        params={"contestant": entry["by"]["contestant"]},
    )
    assert (read.status_code, read.text) == (200, COMPILE_LOG)


async def test_the_organisers_read_the_result_whole(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    grading = await _submitted(client, entered)
    await sign_in_as(client, entered, 7)
    await sign_in_as(client, entered, 20)
    await run_pipelines(client)
    await sign_in_as(client, entered, 7)

    [entry] = (await client.get(f"{TASK}/gradings")).json()
    organised = await _organised(client, entry["by"]["contestant"])

    row = entry["grading"]
    assert (row["id"], row["status"], row["latest"]) == (grading, "done", True)
    assert "log" not in row and "progress" not in row and "result" not in row
    by = entry["by"]
    assert (by["contestant_name"], by["user_id"], by["username"]) == ("carol", 20, "carol")
    [run] = organised["runs"]
    assert (run["id"], run["state"]) == (STARTER_RUN, None)
    assert {"title": "score", "unit": None, "number": "1"} in run["reports"]
    assert {each["title"]: each["word"] for each in run["outcomes"]} == {
        "verdict": "accepted",
        "How it ended": "finished",
    }
    assert run["texts"] == {}


async def test_a_run_that_failed_on_the_platforms_side_is_delayed_to_its_contestant(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submitted(client, entered)

    await _faulted(client)
    detail = await client.get(f"{TASK}/submissions/1")
    await sign_in_as(client, entered, 7)
    [entry] = (await client.get(f"{TASK}/gradings")).json()
    organised = await _organised(client, entry["by"]["contestant"])

    assert detail.json()["grading"]["status"] == "delayed"
    row = entry["grading"]
    assert (row["status"], organised["runs"][0]["state"]) == ("system_error", "system_error")
    assert row["error"]


async def _faulted(client: httpx.AsyncClient) -> None:
    """The run started last ended with its first step's `outputs.json`
    not JSON, a fault of the platform's side."""
    [run] = MACHINES[client].waiting(("grading",))
    await end_run(client, run, {"solution": {"outputs.json": b"not json"}})


async def test_a_result_shows_once_forgejo_says_its_pipeline_ended(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submitted(client, entered)
    machines = MACHINES[client]
    [run] = machines.waiting(("grading",))
    await end_run(client, run, await written_by(machines, run, "accepted"), swept=False)
    before = await client.get(f"{TASK}/submissions/1")
    body = json.dumps(
        {
            "action": "success",
            "run": {
                "id": int(run),
                "repository": {"name": "spring.sum.task", "owner": {"login": "acme"}},
            },
        }
    ).encode()
    secret = machines.setup.settings.event_secret.get_secret_value().encode()

    answered = await client.post(
        EVENTS_PATH,
        content=body,
        headers={
            "X-Forgejo-Signature": hmac.new(secret, body, hashlib.sha256).hexdigest(),
            "X-Forgejo-Event": "workflow_run_success",
        },
    )
    after = await client.get(f"{TASK}/submissions/1")

    assert answered.status_code == 204
    assert before.json()["grading"]["status"] == "grading"
    assert after.json()["grading"]["status"] == "graded"

"""The inputs a task's `show` shows over HTTP, and the staff preview of a
draft `show` (#566). The task's page lists the runs whose inputs are shown
at a moment that has come, by the entry's `of` and the run's place there,
and the settings shown then; an input that is a file is fetched by its
address at the download door, saved under its own name, and a folder by
the address of each file it holds, by whoever reads the page, a visitor
included where the statement is public, and anything not shown now is not
found. The owner of a submission fetches the input of a run its result
shows them, and nobody else does. The preview answers what an entrant would
read at a moment of a made-up graded submission under the draft, with the
runs it hides counted, for an observer of the task alone, and needs nothing
published.
"""

import base64
from typing import Any

import httpx
import yaml
from forge.api.uploads import Door
from forge.testing import FakeForge, Setup, request_text

from tests.integration.conftest import (
    ORIGIN,
    TASK,
    add_task,
    edit_task,
    enter,
    prepared,
    read,
    run_pipelines,
    sign_in_as,
    upload,
)

DOOR = "/-/downloads/door"
DOWNLOADS = "/-/downloads/acme/spring/sum"
SOURCE = b"print(sum(map(int, input().split())))\n"
STARTER_RUNS = "      runs:\n      - of: all\n        fields:\n        - verdict\n        - score\n"
"""The starter's run entry, the last lines of its `show`."""
INPUTS_SHOWN = (
    "      inputs: [time_limit]\n"
    "      runs:\n"
    "        - {of: all, fields: [input, verdict, score]}\n"
)
"""The task's time limit, and each run's input, verdict and score, shown as
soon as a grading ends, and so on the task's page from the start."""
PREVIEW = f"{TASK}/show-preview"
CHECKED = """\
inputs:
  code: {type: folder, title: Solution}
  language: {type: enum, options: [python], title: Language}
  input: {type: file, title: Input}
  answer: {type: file, title: Answer}
  checker: {type: folder, title: Checker}
  checker_manifest: {type: file, title: Checker's program.yaml}
  time_limit: {type: number, title: Time limit, unit: seconds}
  memory_limit: {type: number, title: Memory limit, unit: MB}
steps:
  - id: solution
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: ${{ inputs.language }}
      data:
        input: ${{ inputs.input }}
      cpu_time_limit: ${{ inputs.time_limit }}
      memory_limit: ${{ inputs.memory_limit }}
  - id: compare
    use: unicon/exec
    with:
      program: ["${{ inputs.checker }}"]
      language: python
      manifest: ${{ inputs.checker_manifest }}
      cpu_time_limit: 3
      memory_limit: 256
      data:
        output: ${{ steps.solution.output }}
        answer: ${{ inputs.answer }}
outputs:
  score: ${{ steps.compare.score }}
"""
"""acme/checked: classic with the task's own checker, a folder, in place
of the diff script."""
CHECKER = {
    "checker/check.py": "print('score 1')\n",
    "checker/program.yaml": "values:\n  score: {better: higher, at_least: 0, at_most: 1}\n",
    "checker/data/words.txt": "one\n",
}


async def _showing(client: httpx.AsyncClient, forge: FakeForge, runs: str) -> None:
    """acme/spring/sum with `runs` in place of the starter's run entry,
    saved by ada, with carol signed in again."""
    await sign_in_as(client, forge, 7)
    await edit_task(client, STARTER_RUNS, runs)
    await sign_in_as(client, forge, 20)


async def _submitted(client: httpx.AsyncClient, forge: FakeForge) -> None:
    """carol's first submission of acme/spring/sum, graded."""
    made = await upload(client, forge, SOURCE)
    submitted = await client.post(
        f"{TASK}/submissions",
        json={
            "idempotency_key": "key-0001-aaaa",
            "inputs": {"code": {"uploads": [made["id"]]}, "language": {"value": "python"}},
        },
        headers=ORIGIN,
    )
    assert submitted.status_code == 201, submitted.text
    await run_pipelines(client)


async def _opened(client: httpx.AsyncClient, address: str) -> httpx.Response:
    """What the proxy asks for a download, with the header it sends."""
    return await client.get(DOOR, headers={"X-Original-URI": address})


def _door(opened: httpx.Response) -> Door:
    assert opened.status_code == 204, opened.text
    return Door(opened.headers["X-Forge-Path"], opened.headers["X-Forge-Authorization"])


async def test_the_task_page_lists_the_runs_and_settings_shown_and_serves_their_files(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    await _showing(client, entered, INPUTS_SHOWN)

    page = (await client.get(f"{TASK}/page")).json()
    listed = await client.get(f"{TASK}/runs/all/1/inputs/input")

    assert page["shown_inputs"] == {"time_limit": 2}
    assert page["runs"] == [
        {
            "group": "all",
            "place": 1,
            "key": {"input": {"file": "1.in"}},
        }
    ]
    address = f"{DOWNLOADS}/runs/all/1/inputs/input"
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"files": [{"path": None, "download": address}]}
    opened = await _opened(client, address)
    assert await entered.content.fetch(_door(opened)) == b"1 2\n"
    # Saved under the file's own name, which the run's key already shows.
    assert opened.headers["X-Download-Disposition"] == 'attachment; filename="1.in"'


async def test_an_input_not_shown_now_is_not_found_and_its_file_not_served(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    await _showing(client, entered, INPUTS_SHOWN)

    # The answer is not shown, there is no second run, and a setting given
    # as a number has no file; each answers as one that is not there.
    for path in (
        "runs/all/1/inputs/answer",
        "runs/all/2/inputs/input",
        "runs/sample/1/inputs/input",
        "inputs/time_limit",
        "inputs/memory_limit",
        "inputs/nothing",
    ):
        found = await client.get(f"{TASK}/{path}")
        assert (found.status_code, found.json()["code"]) == (404, "not_found"), path
        refused = await _opened(client, f"{DOWNLOADS}/{path}")
        assert refused.status_code == 403, path
        assert "X-Forge-Path" not in refused.headers
    # An address of no file's shape is refused at the door the same way:
    # no place, a place that is none, a path below a file, an empty segment.
    for path in (
        "runs/all/inputs/input",
        "runs/all/0/inputs/input",
        "runs/all/1/inputs/input/1.in",
        "runs/all/1/inputs/input/",
        "runs/all/1/inputs/%2E%2E%2Ftask.yaml",
    ):
        refused = await _opened(client, f"{DOWNLOADS}/{path}")
        assert refused.status_code == 403, path


async def test_a_visitor_fetches_a_shown_input_where_the_statement_is_public(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    await _showing(client, entered, INPUTS_SHOWN)
    client.cookies.clear()

    statement = (await client.get("/api/v1/public/contests/acme/spring/tasks/sum")).json()
    listed = await client.get(f"{TASK}/runs/all/1/inputs/input")
    hidden = await client.get(f"{TASK}/runs/all/1/inputs/answer")
    opened = await _opened(client, f"{DOWNLOADS}/runs/all/1/inputs/input")

    assert statement["shown_inputs"] == {"time_limit": 2}
    assert [(run["group"], run["place"]) for run in statement["runs"]] == [("all", 1)]
    assert listed.status_code == 200, listed.text
    assert hidden.status_code == 404
    assert await entered.content.fetch(_door(opened)) == b"1 2\n"


async def test_the_owner_fetches_the_input_of_a_run_their_submission_shows_them(
    client: httpx.AsyncClient, entered: FakeForge, held_setup: Setup
) -> None:
    await _showing(client, entered, INPUTS_SHOWN)
    await _submitted(client, entered)

    [run] = (await client.get(f"{TASK}/submissions/1")).json()["grading"]["runs"]
    listed = await client.get(f"{TASK}/submissions/1/runs/all/1/inputs/input")
    answer = await client.get(f"{TASK}/submissions/1/runs/all/1/inputs/answer")

    assert (run["group"], run["place"], run["key"]) == ("all", 1, {"input": {"file": "1.in"}})
    address = f"{DOWNLOADS}/1/runs/all/1/inputs/input"
    assert listed.json() == {"files": [{"path": None, "download": address}]}
    assert await entered.content.fetch(_door(await _opened(client, address))) == b"1 2\n"
    assert answer.status_code == 404
    # Nobody else fetches it: another entrant has no such submission, and
    # with no session the door asks for one.
    entered.add_user(30, "dave")
    await enter(client, entered, held_setup, 30)
    theirs = await client.get(f"{TASK}/submissions/1/runs/all/1/inputs/input")
    assert (theirs.status_code, theirs.json()["code"]) == (404, "not_found")
    assert (await _opened(client, address)).status_code == 403
    client.cookies.clear()
    assert (await _opened(client, address)).status_code == 401


async def _preview(client: httpx.AsyncClient, **body: Any) -> httpx.Response:
    return await client.post(PREVIEW, json=body, headers=ORIGIN)


async def test_the_preview_answers_what_an_entrant_would_read_of_a_made_up_submission(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    refused = await _preview(client, show={}, moment="always")
    await sign_in_as(client, entered, 7)
    draft = {
        "always": {"values": ["score"]},
        "after_deadline": {"runs": [{"of": "all", "fields": ["input", "verdict"]}]},
    }

    before = await _preview(client, show=draft, moment="always")
    after = await _preview(client, show=draft, moment="after_deadline")

    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert before.status_code == 200, before.text
    assert (before.json()["moment"], before.json()["hidden"]) == ("always", 1)
    result = before.json()["result"]
    assert result["status"] == "graded"
    assert [(value["name"], value["number"]) for value in result["run_values"]] == [("score", "1")]
    assert result["runs"] == []
    # The deadline's list alone, the values listed always beside it.
    [run] = after.json()["result"]["runs"]
    assert after.json()["hidden"] == 0
    assert (run["group"], run["place"], run["reports"], run["texts"]) == ("all", 1, [], {})
    assert run["key"] == {"input": {"file": "1.in"}}
    # An outcome is its first word, in its colour.
    assert run["outcomes"] == [{"word": "accepted", "colour": "green", "title": "verdict"}]
    # The made-up result of each run, by output name.
    [sample] = before.json()["sample"]
    assert (sample["verdict"], sample["ended"], sample["score"]) == (
        {"word": "accepted", "colour": "green"},
        {"word": "finished", "colour": "green"},
        "1",
    )


async def test_the_preview_checks_the_draft_alone_and_needs_no_publication(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    await sign_in_as(client, entered, 7)

    wrong = await _preview(
        client,
        show={"always": {"values": ["nothing"], "runs": [{"of": "sample", "fields": ["verdict"]}]}},
        moment="always",
    )
    old = await _preview(client, show={"now": ["score"]}, moment="always")
    later = await add_task(client, entered, "later")
    unpublished = await client.post(
        f"{later}/show-preview", json={"show": {}, "moment": "always"}, headers=ORIGIN
    )

    assert (wrong.status_code, wrong.json()["code"]) == (422, "invalid_definition")
    assert [problem["path"] for problem in wrong.json()["errors"]] == [
        ["scoring", "show", "always", "values", 0],
        ["scoring", "show", "always", "runs", 0, "of"],
    ]
    assert (old.status_code, old.json()["code"]) == (422, "invalid_definition")
    assert old.json()["errors"][0]["path"][:2] == ["scoring", "show"]
    assert unpublished.status_code == 200, unpublished.text


async def test_the_grid_asks_what_a_draft_hides_of_what_entrants_are_shown_now(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    await sign_in_as(client, entered, 7)
    same = {
        "always": {"values": ["score"], "runs": [{"of": "all", "fields": ["verdict", "score"]}]}
    }

    async def hidden(show: dict[str, Any]) -> httpx.Response:
        return await client.post(f"{TASK}/show-hidden", json={"show": show}, headers=ORIGIN)

    emptied, kept, wrong = (
        await hidden({}),
        await hidden(same),
        await hidden({"always": {"values": ["nothing"]}}),
    )

    # The running contest has served the task, so what it shows has been shown.
    assert emptied.status_code == 200, emptied.text
    assert emptied.json() == {
        "values": ["score"],
        "inputs": [],
        "outputs": [],
        "runs": ["verdict", "score"],
    }
    assert kept.json() == {"values": [], "inputs": [], "outputs": [], "runs": []}
    assert (wrong.status_code, wrong.json()["code"]) == (422, "invalid_definition")


async def _checked(client: httpx.AsyncClient, forge: FakeForge) -> None:
    """acme/spring/sum on acme/checked@v1, its checker the folder `checker/`
    and shown always among its settings, saved by ada, with carol signed in
    again."""
    await sign_in_as(client, forge, 7)
    made = await client.post(
        "/api/v1/workflows", json={"owner": "acme", "name": "checked"}, headers=ORIGIN
    )
    assert made.status_code == 201, made.text
    draft = (await client.get("/api/v1/workflows/acme/checked/draft")).json()
    saved = await client.put(
        "/api/v1/workflows/acme/checked/draft",
        json={"request": yaml.safe_load(CHECKED), "token": draft["token"]},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    made = await client.post(
        "/api/v1/workflows/acme/checked/versions", json={"version": "v1"}, headers=ORIGIN
    )
    assert made.status_code == 201, made.text
    task = await read(client, f"{TASK}/request")
    content = (
        request_text(task["request"])
        .decode()
        .replace("unicon/classic@v6", "acme/checked@v1")
        .replace(
            "  memory_limit: 256\n",
            "  memory_limit: 256\n  checker: checker/\n  checker_manifest: checker/program.yaml\n",
        )
        # Its workflow gives no verdict.
        .replace(STARTER_RUNS, f"      inputs: [checker]\n{STARTER_RUNS}")
        .replace("        - verdict\n", "")
    )
    body = {
        "request": {"request": yaml.safe_load(content), "token": task["token"]},
        "changes": [
            *(
                {
                    "path": path,
                    "encoding": "base64",
                    "content": base64.b64encode(text.encode()).decode(),
                    "token": None,
                }
                for path, text in CHECKER.items()
            ),
        ],
        "confirm": True,
    }
    saved = await client.post(f"{TASK}/save", json=body, headers=ORIGIN)
    # The contest is running, so the save asks first, naming the change of
    # workflow among what it asks about.
    assert saved.status_code == 409, saved.text
    asked = {**body, "asked": saved.json()["asked"]}
    saved = await prepared(client, await client.post(f"{TASK}/save", json=asked, headers=ORIGIN))
    assert saved.status_code == 200 and "number" in saved.json(), saved.text
    await run_pipelines(client, pipelines=("save",))
    await sign_in_as(client, forge, 20)


async def test_a_shown_folder_lists_its_files_and_serves_each_and_nothing_else(
    client: httpx.AsyncClient, entered: FakeForge
) -> None:
    await _checked(client, entered)

    page = (await client.get(f"{TASK}/page")).json()
    listed = await client.get(f"{TASK}/inputs/checker")

    assert page["shown_inputs"] == {"checker": {"folder": "checker/"}}
    # A step reads the folder, so no name in it needs quoting in its address.
    address = f"{DOWNLOADS}/inputs/checker"
    assert listed.status_code == 200, listed.text
    assert listed.json() == {
        "files": [
            {"path": "check.py", "download": f"{address}/check.py"},
            {"path": "data/words.txt", "download": f"{address}/data/words.txt"},
            {"path": "program.yaml", "download": f"{address}/program.yaml"},
        ]
    }
    opened = await _opened(client, f"{address}/data/words.txt")
    assert await entered.content.fetch(_door(opened)) == b"one\n"
    assert opened.headers["X-Download-Disposition"] == 'attachment; filename="words.txt"'
    # The folder asked for whole, a file it does not hold, and a path out of
    # it are each refused as one that is not there.
    for path in ("", "/nothing.py", "/..%2F..%2Ftask.yaml", "/../task.yaml", "/%2E%2E/task.yaml"):
        refused = await _opened(client, f"{address}{path}")
        assert refused.status_code == 403, path
        assert "X-Forge-Path" not in refused.headers

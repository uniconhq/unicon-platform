"""Making a workflow, under the caller's own username or under an org where
they hold the manager role or above, then editing, versioning and sharing it.
"""

from copy import deepcopy
from typing import Any

import httpx
import pytest

from tests.http.integration.conftest import ACME, BUILT_FILES, ORIGIN, sign_in, sign_in_as
from unicon.domain.roles import Role
from unicon.testing import CLASSIC_REQUEST, FakeAdapters


async def test_a_person_makes_a_workflow_under_their_own_name(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)

    made = await client.post(
        "/api/v1/workflows", json={"owner": "bob", "name": "tuned"}, headers=ORIGIN
    )

    assert made.status_code == 201, made.text
    assert made.json() == {"owner": "bob", "name": "tuned"}
    repo = acme.state.repos[("bob", "tuned.workflow")]
    assert (repo.private, repo.platform_only, repo.reserved) == (False, True, {""})
    assert repo.files.keys() >= BUILT_FILES


async def test_an_empty_new_workflow_has_no_version_and_one_problem(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    await client.post("/api/v1/workflows", json={"owner": "bob", "name": "empty"}, headers=ORIGIN)
    page = (await client.get("/api/v1/workflows/bob/empty")).json()
    draft = (await client.get("/api/v1/workflows/bob/empty/draft")).json()
    assert page["versions"] == []
    assert draft["request"]["steps"] == []
    checked = await client.post(
        "/api/v1/workflows/check", json={"request": draft["request"]}, headers=ORIGIN
    )
    assert checked.json()["problems"] == [
        {
            "path": ["steps"],
            "message": "A workflow needs at least one step. Add one from the tray.",
            "step": None,
        }
    ]
    refused = await client.post(
        "/api/v1/workflows/bob/empty/versions", json={"version": "v1"}, headers=ORIGIN
    )
    assert refused.status_code == 422
    assert refused.json()["errors"] == [
        {"path": ["steps"], "message": "A workflow needs at least one step. Add one from the tray."}
    ]


@pytest.mark.parametrize("role", [Role.MANAGER, Role.ADMIN])
async def test_a_manager_or_admin_of_the_org_makes_one_in_the_org(
    client: httpx.AsyncClient, acme: FakeAdapters, role: Role
) -> None:
    await acme.orgs.grant_role(8, ACME, role)
    await sign_in_as(client, acme, 8)

    made = await client.post(
        "/api/v1/workflows", json={"owner": "acme", "name": "tuned"}, headers=ORIGIN
    )

    assert made.status_code == 201, made.text
    assert made.json() == {"owner": "acme", "name": "tuned"}
    assert ("acme", "tuned.workflow") in acme.state.repos


@pytest.mark.parametrize(
    ("observer", "owner"),
    [(True, "acme"), (False, "acme"), (False, "nowhere"), (False, "ada")],
    ids=["observer", "no role", "no such org", "another person"],
)
async def test_anyone_else_is_refused_alike(
    client: httpx.AsyncClient, acme: FakeAdapters, observer: bool, owner: str
) -> None:
    if observer:
        await acme.orgs.grant_role(8, ACME, Role.OBSERVER)
    await sign_in_as(client, acme, 8)

    refused = await client.post(
        "/api/v1/workflows", json={"owner": owner, "name": "tuned"}, headers=ORIGIN
    )

    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"
    assert refused.json()["detail"] == (
        f"This needs the manager role at {owner}. Ask an admin of {owner} if you need it."
    )
    assert acme.calls_to("create_workflow") == []


async def test_a_name_that_breaks_the_rules_is_invalid(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in(client, acme)

    refused = await client.post(
        "/api/v1/workflows", json={"owner": "ada", "name": "Tuned!"}, headers=ORIGIN
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_name"


async def test_a_name_the_owner_has_already_is_a_conflict(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in(client, acme)
    body = {"owner": "acme", "name": "tuned"}
    first = await client.post("/api/v1/workflows", json=body, headers=ORIGIN)
    assert first.status_code == 201, first.text

    again = await client.post("/api/v1/workflows", json=body, headers=ORIGIN)

    assert again.status_code == 409
    assert again.json()["code"] == "conflict"


async def test_making_a_workflow_needs_a_session(client: httpx.AsyncClient) -> None:
    refused = await client.post(
        "/api/v1/workflows", json={"owner": "ada", "name": "tuned"}, headers=ORIGIN
    )

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"


async def test_making_a_workflow_needs_the_apps_origin(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in(client, acme)

    refused = await client.post(
        "/api/v1/workflows",
        json={"owner": "ada", "name": "tuned"},
        headers={"Origin": "http://elsewhere.test"},
    )

    assert refused.status_code == 403
    assert refused.json()["code"] == "origin_mismatch"
    assert acme.calls_to("create_workflow") == []


# Editing, versioning and sharing


async def _own(client: httpx.AsyncClient, acme: FakeAdapters) -> None:
    await sign_in_as(client, acme, 8)
    made = await client.post(
        "/api/v1/workflows", json={"owner": "bob", "name": "tuned"}, headers=ORIGIN
    )
    assert made.status_code == 201, made.text
    repo = acme.state.repos[("bob", "tuned.workflow")]
    acme.state.commit(
        repo, acme.state.repos[("unicon", "classic.workflow")].files, "Write workflow files", 8
    )


async def test_the_owner_reads_saves_and_versions_a_workflow(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)

    page = await client.get("/api/v1/workflows/bob/tuned")
    assert page.status_code == 200, page.text
    body = page.json()
    assert (body["owner"], body["name"], body["editable"]) == ("bob", "tuned", True)
    assert body["versions"] == []
    draft = (await client.get("/api/v1/workflows/bob/tuned/draft")).json()
    request = draft["request"]
    request["steps"][1]["with"]["cpu_time_limit"] = 4
    # The packages the workflow's own programs use go with it.
    request["environment"] = {"python": {"packages": ["six"]}}
    saved = await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={"request": request, "token": draft["token"]},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["request"] == request
    assert (await client.get("/api/v1/workflows/bob/tuned/draft")).json() == saved.json()
    stale = await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={"request": request, "token": draft["token"]},
        headers=ORIGIN,
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "conflict"

    made = await client.post(
        "/api/v1/workflows/bob/tuned/versions", json={"version": "v1"}, headers=ORIGIN
    )
    assert made.status_code == 201, made.text
    assert made.json() == {"version": "v1"}
    read = await client.get("/api/v1/workflows/bob/tuned/versions/v1")
    assert read.json()["request"] == request
    language = next(each for each in read.json()["inputs"] if each["id"] == "language")
    assert language["options"][:2] == [{"id": "c", "name": "C"}, {"id": "cpp", "name": "C++"}]


async def test_a_check_takes_the_request_and_answers_each_problem_at_its_path(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    named = {"inputs": {"Bad": {"type": "number"}}, "steps": [{"id": "a", "use": "unicon/exec"}]}

    checked = await client.post("/api/v1/workflows/check", json={"request": named}, headers=ORIGIN)
    neither = await client.post("/api/v1/workflows/check", json={}, headers=ORIGIN)

    assert checked.status_code == 200, checked.text
    assert [problem["path"] for problem in checked.json()["problems"]] == [["inputs", "Bad"]]
    assert neither.status_code == 422


async def test_a_check_warns_of_an_answer_given_to_the_contestants_program(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    leaking = deepcopy(CLASSIC_REQUEST)
    leaking["steps"][0]["with"]["data"]["answer"] = "${{ inputs.answer }}"

    checked = await client.post(
        "/api/v1/workflows/check", json={"request": leaking}, headers=ORIGIN
    )

    assert checked.json()["problems"] == []
    assert checked.json()["warnings"] == [
        {
            "path": ["steps", 0, "with", "data"],
            "message": "solution is given answer, so a contestant's program can copy it. "
            "Remove it, unless contestants may know it.",
            "step": "solution",
        }
    ]


async def test_a_check_answers_with_the_pipes_the_links_make(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    exec_ = {"use": "unicon/exec", "with": {}}
    linked = {
        "steps": [{"id": "contestant", **exec_}, {"id": "judge", **exec_}],
        "links": ["contestant <-> judge", "not a link"],
    }

    checked = await client.post("/api/v1/workflows/check", json={"request": linked}, headers=ORIGIN)

    assert checked.json()["pipes"] == [
        {
            "link": 0,
            "writer": "contestant",
            "reader": "judge",
            "written": "/pipes/to_judge",
            "read": "/pipes/from_contestant",
        },
        {
            "link": 0,
            "writer": "judge",
            "reader": "contestant",
            "written": "/pipes/to_contestant",
            "read": "/pipes/from_judge",
        },
    ]


async def test_a_version_named_other_than_v_and_a_whole_number_is_refused_at_its_name(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)

    refused = await client.post(
        "/api/v1/workflows/bob/tuned/versions", json={"version": "beta"}, headers=ORIGIN
    )
    made = await client.post(
        "/api/v1/workflows/bob/tuned/versions", json={"version": "v1"}, headers=ORIGIN
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_name"
    assert refused.json()["detail"] == (
        "'beta' cannot be used as a version. Name a version v and a whole number from 1, "
        "with no leading zero, such as v1, v2 or v10."
    )
    assert made.status_code == 201, made.text


async def test_a_draft_main_yml_cannot_hold_or_a_change_to_values_yaml_is_refused(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)
    draft = (await client.get("/api/v1/workflows/bob/tuned/draft")).json()
    request = draft["request"]
    renamed = {**request, "steps": [{**request["steps"][0], "id": "Solver"}, *request["steps"][1:]]}

    named = await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={"request": renamed, "token": draft["token"]},
        headers=ORIGIN,
    )
    values = await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={
            "request": request,
            "token": draft["token"],
            "changes": [{"path": "values.yaml", "token": None, "content": "steps: {}\n"}],
        },
        headers=ORIGIN,
    )

    assert (named.status_code, named.json()["code"]) == (422, "invalid_definition")
    assert [error["path"] for error in named.json()["errors"]] == [["steps", 0, "id"]]
    assert (values.status_code, values.json()["code"]) == (422, "invalid_inputs")
    assert (await client.get("/api/v1/workflows/bob/tuned/draft")).json() == draft


async def test_a_version_of_a_draft_with_problems_is_refused_with_each_path(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)
    draft = (await client.get("/api/v1/workflows/bob/tuned/draft")).json()
    broken = draft["request"]
    broken["steps"][1]["with"]["data"]["output"] = "${{ steps.solver.output }}"
    saved = await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={"request": broken, "token": draft["token"]},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text

    refused = await client.post(
        "/api/v1/workflows/bob/tuned/versions", json={"version": "v1"}, headers=ORIGIN
    )

    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_definition"
    assert refused.json()["errors"] == [
        {
            "path": ["steps", 1, "with", "data", "output"],
            "message": "There is no step called solver before this one.",
        }
    ]


async def test_check_answers_every_problem_at_its_path_and_writes_nothing(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    # A workflow's input takes one value, so each program is a plain
    # reference here.
    unknown = {
        **CLASSIC_REQUEST,
        "steps": [
            {**step, "use": "acme/nothing@v1", "with": {**step["with"], "program": program}}
            for step in CLASSIC_REQUEST["steps"]
            for program in step["with"]["program"]
        ],
    }

    good = await client.post(
        "/api/v1/workflows/check", json={"request": CLASSIC_REQUEST}, headers=ORIGIN
    )
    bad = await client.post("/api/v1/workflows/check", json={"request": unknown}, headers=ORIGIN)

    assert good.json() == {"problems": [], "warnings": [], "pipes": []}
    assert bad.status_code == 200, bad.text
    assert [problem["path"] for problem in bad.json()["problems"]] == [
        ["steps", 0, "use"],
        ["steps", 1, "use"],
    ]
    assert "cannot open acme/nothing@v1" in bad.json()["problems"][0]["message"]


async def test_anyone_signed_in_reads_a_workflow_and_only_its_owner_changes_it(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)
    await client.post(
        "/api/v1/workflows/bob/tuned/versions", json={"version": "v1"}, headers=ORIGIN
    )

    await sign_in_as(client, acme, 7)
    as_ada = await client.get("/api/v1/workflows/bob/tuned")
    assert as_ada.status_code == 200
    assert as_ada.json()["editable"] is False
    assert (await client.get("/api/v1/workflows/bob/tuned/draft")).status_code == 403
    assert (await client.get("/api/v1/workflows/bob/tuned/versions/v1")).status_code == 200
    refused = await client.put(
        "/api/v1/workflows/bob/tuned/draft", json={"request": {}, "token": None}, headers=ORIGIN
    )
    assert refused.status_code == 403


async def test_a_person_lists_what_they_may_read(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)

    listed = await client.get("/api/v1/workflows")

    assert listed.status_code == 200
    assert [(item["owner"], item["name"], item["editable"]) for item in listed.json()] == [
        ("bob", "tuned", True),
    ]


async def test_a_copy_is_a_new_workflow(client: httpx.AsyncClient, acme: FakeAdapters) -> None:
    await sign_in_as(client, acme, 8)

    copied = await client.post(
        "/api/v1/workflow-copies",
        json={"source": "unicon/classic@v6", "owner": "bob", "name": "mine"},
        headers=ORIGIN,
    )
    gone = await client.post(
        "/api/v1/workflow-combinations",
        json={"sources": ["unicon/classic@v6"], "owner": "bob", "name": "both"},
        headers=ORIGIN,
    )

    assert copied.status_code == 201, copied.text
    assert copied.json() == {"owner": "bob", "name": "mine"}
    assert acme.state.repos[("bob", "mine.workflow")].private is False
    assert gone.status_code == 404


async def test_the_primitives_are_listed_with_their_ports(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)

    listed = await client.get("/api/v1/primitives")

    assert listed.status_code == 200
    by_ref = {item["ref"]: item for item in listed.json()}
    assert sorted(by_ref) == ["unicon/exec"]
    assert "version" not in by_ref["unicon/exec"]
    run = by_ref["unicon/exec"]
    assert (run["name"], run["title"]) == ("exec", "Run programs")
    assert "inputs" not in run and "outputs" not in run
    assert sorted(run["forms"]) == ["build", "one", "programs"]
    # Unicon gives each program its packages, on either form.
    assert all("environment" not in form["inputs"] for form in run["forms"].values())
    programs = run["forms"]["programs"]["inputs"]["programs"]["inputs"]
    assert "environment" not in programs and "language" in programs
    build = run["forms"]["build"]
    assert build["inputs"]["source"] == {
        "type": "folder",
        "options": None,
        "optional": False,
        "runs": True,
        "many": True,
        "reserved": False,
        "description": (
            "The program's code, one file or folder or several, put in one folder, "
            "where two may not hold the same name."
        ),
        "outcomes": None,
        "better": None,
        "at_least": None,
        "at_most": None,
        "inputs": None,
        "outputs": None,
        # A file fits a folder port.
        "accepts": ["file", "folder"],
    }
    assert build["inputs"]["entry"]["optional"] is True
    assert build["outputs"]["outcome"]["accepts"] is None
    # Only the declaration's own outcome port is reserved.
    assert build["outputs"]["outcome"]["reserved"] is True
    assert run["forms"]["one"]["outputs"]["log"]["reserved"] is False
    assert build["limits"]["memory_mb"] == 64
    assert build["outputs"]["outcome"]["outcomes"] == {
        "finished": "green",
        "compile_error": "purple",
    }
    one = run["forms"]["one"]
    assert one["outputs_from"] == "manifest"
    assert one["inputs"]["program"]["runs"] is True
    assert one["outputs"]["log"]["type"] == "text"
    assert one["limits_from"]["time_ms"] == [
        {"input": "cpu_time_limit", "sum": None, "max": None, "scale": "2000", "add": "3000"},
        {"input": "wall_time_limit", "sum": None, "max": None, "scale": "1000", "add": "2000"},
    ]
    # exec's own room; the compile box comes from the language.
    assert one["limits"]["memory_mb"] == 64
    assert one["limits_from"]["memory_mb"][1] == {
        "input": "language",
        "sum": None,
        "max": None,
        "scale": "1",
        "add": "64",
    }


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/v1/workflows", None),
        ("GET", "/api/v1/workflows/bob/tuned", None),
        ("PUT", "/api/v1/workflows/bob/tuned/draft", {"request": {}, "token": None}),
        ("POST", "/api/v1/workflows/bob/tuned/versions", {"version": "v1"}),
        ("GET", "/api/v1/workflows/bob/tuned/versions/v1", None),
        ("POST", "/api/v1/workflows/check", {"request": {}}),
        ("POST", "/api/v1/workflow-copies", {"source": "a/b@v1", "owner": "bob", "name": "c"}),
        ("GET", "/api/v1/workflows/bob/tuned/versions/v1/box", None),
        ("GET", "/api/v1/primitives", None),
    ],
)
async def test_every_workflow_route_needs_a_session(
    client: httpx.AsyncClient, method: str, path: str, body: object
) -> None:
    refused = await client.request(method, path, json=body, headers=ORIGIN)

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"


async def test_a_version_of_a_save_someone_has_saved_over_is_a_conflict(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)
    draft = (await client.get("/api/v1/workflows/bob/tuned/draft")).json()
    draft["request"]["description"] = "One."
    first = await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={"request": draft["request"], "token": draft["token"]},
        headers=ORIGIN,
    )
    draft["request"]["description"] = "Two."
    await client.put(
        "/api/v1/workflows/bob/tuned/draft",
        json={"request": draft["request"], "token": first.json()["token"]},
        headers=ORIGIN,
    )

    refused = await client.post(
        "/api/v1/workflows/bob/tuned/versions",
        json={"version": "v1", "token": first.json()["token"]},
        headers=ORIGIN,
    )

    assert refused.status_code == 409
    assert refused.json()["code"] == "conflict"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PUT", "/api/v1/workflows/bob/tuned/draft", {"request": {}, "token": None}),
        ("POST", "/api/v1/workflows/bob/tuned/versions", {"version": "v1"}),
        (
            "POST",
            "/api/v1/workflow-copies",
            {"source": "unicon/classic@v6", "owner": "bob", "name": "c"},
        ),
    ],
)
async def test_someone_else_may_not_change_a_persons_workflow(
    client: httpx.AsyncClient, acme: FakeAdapters, method: str, path: str, body: object
) -> None:
    await _own(client, acme)
    await sign_in_as(client, acme, 7)

    refused = await client.request(method, path, json=body, headers=ORIGIN)

    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"


_HELD: dict[str, Any] = {
    "description": "Holds a run until its limit.",
    "inputs": {
        "code": {"type": "folder", "title": "Code"},
        "cap": {"type": "number", "title": "Limit", "unit": "seconds"},
        "note": {"type": "text", "optional": True, "title": "Note"},
    },
    "steps": [
        {
            "id": "run",
            "use": "unicon/exec",
            "with": {
                "program": ["${{ inputs.code }}"],
                "language": "python",
                "entry": "${{ inputs.note }}",
                "cpu_time_limit": "${{ inputs.cap }}",
                "memory_limit": 256,
            },
        }
    ],
    "outputs": {"time_ms": "${{ steps.run.time_ms }}"},
}


async def _save(
    client: httpx.AsyncClient, name: str, request: dict[str, Any], token: str | None
) -> str:
    saved = await client.put(
        f"/api/v1/workflows/bob/{name}/draft",
        json={"request": request, "token": token},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    token = saved.json()["token"]
    assert isinstance(token, str)
    return token


async def test_a_box_answers_a_workflow_version_and_one_not_there(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    made = await client.post(
        "/api/v1/workflows", json={"owner": "bob", "name": "held"}, headers=ORIGIN
    )
    assert made.status_code == 201, made.text
    token = (await client.get("/api/v1/workflows/bob/held/draft")).json()["token"]
    token = await _save(client, "held", _HELD, token)
    version = await client.post(
        "/api/v1/workflows/bob/held/versions",
        json={"version": "v1", "token": token},
        headers=ORIGIN,
    )
    assert version.status_code == 201, version.text
    token = await _save(client, "held", {**_HELD, "description": "Holds a run, again."}, token)
    again = await client.post(
        "/api/v1/workflows/bob/held/versions",
        json={"version": "v2", "token": token},
        headers=ORIGIN,
    )
    assert again.status_code == 201, again.text

    face = await client.get("/api/v1/workflows/bob/held/versions/v1/box")
    classic = await client.get("/api/v1/workflows/unicon/classic/versions/v6/box")
    repeated = await client.get(
        "/api/v1/workflows/unicon/classic/versions/v6/box",
        params={"repeated": ["input", "answer"]},
    )

    assert face.status_code == 200, face.text
    assert face.json() == {
        "inputs": [
            {
                "name": "code",
                "type": "folder",
                "options": None,
                "optional": False,
                "title": "Code",
                "unit": None,
                "accepts": ["file", "folder"],
            },
            {
                "name": "cap",
                "type": "number",
                "options": None,
                "optional": False,
                "title": "Limit",
                "unit": "seconds",
                "accepts": ["number"],
            },
            {
                "name": "note",
                "type": "text",
                "options": None,
                "optional": True,
                "title": "Note",
                "unit": None,
                # A scalar fits a text port.
                "accepts": ["text", "number", "boolean", "enum"],
            },
        ],
        "outputs": [
            {
                "name": "time_ms",
                "type": "number",
                "title": None,
                "unit": None,
                "better": "lower",
                "at_least": "0",
                "at_most": None,
                "kind": "number",
                "once": None,
                "outcomes": None,
            }
        ],
        "newer_version": "v2",
        "description": "Holds a run until its limit.",
    }
    assert classic.status_code == 200, classic.text
    assert [each["name"] for each in classic.json()["inputs"]] == [
        "code",
        "language",
        "input",
        "answer",
        "time_limit",
        "memory_limit",
    ]
    assert [each["name"] for each in classic.json()["outputs"]] == [
        "verdict",
        "score",
        "ended",
        "time_ms",
        "memory_kb",
        "log",
    ]
    # Given the inputs a task repeats, each output says whether it is given
    # once, which `show` lists under `outputs`, or for each run; without
    # them, only an output whose port says so is known to be once.
    assert {each["name"]: each["once"] for each in classic.json()["outputs"]} == {
        "verdict": None,
        "score": None,
        "ended": None,
        "time_ms": None,
        "memory_kb": None,
        "log": True,
    }
    assert {each["name"]: each["once"] for each in repeated.json()["outputs"]} == {
        "verdict": False,
        "score": False,
        "ended": False,
        "time_ms": False,
        "memory_kb": False,
        "log": True,
    }
    assert {each["name"]: each["kind"] for each in classic.json()["outputs"]} == {
        "verdict": "text",
        "score": "number",
        "ended": "text",
        "time_ms": "number",
        "memory_kb": "number",
        "log": "text",
    }
    outcomes = {each["name"]: each["outcomes"] for each in classic.json()["outputs"]}
    assert (outcomes["verdict"], outcomes["score"]) == (
        {"accepted": "green", "wrong_answer": "red"},
        None,
    )
    assert outcomes["ended"] == {
        "finished": "green",
        "time_limit": "amber",
        "memory_limit": "amber",
        "output_limit": "amber",
        "crashed": "red",
    }

    await sign_in_as(client, acme, 7)
    assert (await client.get("/api/v1/workflows/bob/held/versions/v1/box")).status_code == 200
    refused = await client.get("/api/v1/workflows/bob/held/versions/v3/box")
    assert refused.status_code == 404
    assert refused.json()["code"] == "not_found"


async def test_checking_a_draft_that_holds_its_own_workflow_names_the_step(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    await client.post("/api/v1/workflows", json={"owner": "bob", "name": "held"}, headers=ORIGIN)
    token = (await client.get("/api/v1/workflows/bob/held/draft")).json()["token"]
    token = await _save(client, "held", _HELD, token)
    made = await client.post(
        "/api/v1/workflows/bob/held/versions",
        json={"version": "v1", "token": token},
        headers=ORIGIN,
    )
    assert made.status_code == 201, made.text
    closing = {"steps": [{"id": "again", "use": "bob/held@v1"}]}
    token = await _save(client, "held", closing, token)

    checked = await client.post(
        "/api/v1/workflows/check",
        json={"request": closing, "owner": "bob", "name": "held"},
        headers=ORIGIN,
    )
    refused = await client.post(
        "/api/v1/workflows/bob/held/versions",
        json={"version": "v2", "token": token},
        headers=ORIGIN,
    )

    assert checked.status_code == 200, checked.text
    assert checked.json()["problems"] == [
        {
            "path": ["steps", 0, "use"],
            "message": (
                "`again` uses bob/held@v1, and bob/held is already on that path, so the "
                "workflow would hold itself."
            ),
            "step": "again",
        }
    ]
    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_definition"
    assert refused.json()["errors"][0]["step"] == "again"


async def test_search_and_withdrawing_a_version_keep_its_content_readable(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await _own(client, acme)
    made = await client.post(
        "/api/v1/workflows/bob/tuned/versions", json={"version": "v1"}, headers=ORIGIN
    )
    assert made.status_code == 201, made.text
    found = await client.get("/api/v1/workflow-search", params={"q": "tuned", "scope": "mine"})
    assert found.status_code == 200, found.text
    assert [item["name"] for item in found.json()["items"]] == ["tuned"]
    assert found.json()["next"] is None
    path = "/api/v1/workflows/bob/tuned/versions/v1/yank"
    refused = await client.post(
        path, json={"reason": "Replace the checker"}, headers={"Origin": "http://elsewhere.test"}
    )
    assert refused.status_code == 403
    for reason in ("", "x" * 2049):
        bad = await client.post(path, json={"reason": reason}, headers=ORIGIN)
        assert bad.status_code == 422
        assert bad.json()["code"] == "validation_error"
    assert (await client.get("/api/v1/workflows/bob/tuned")).json()["yanked"] == {}
    stopped = await client.post(path, json={"reason": "Replace the checker"}, headers=ORIGIN)
    assert stopped.status_code == 204, stopped.text
    page = (await client.get("/api/v1/workflows/bob/tuned")).json()
    assert page["yanked"]["v1"]["reason"] == "Replace the checker"
    assert (await client.get("/api/v1/workflows/bob/tuned/versions/v1")).status_code == 200
    resumed = await client.delete(path, headers=ORIGIN)
    assert resumed.status_code == 204, resumed.text
    assert (await client.get("/api/v1/workflows/bob/tuned")).json()["yanked"] == {}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/v1/workflow-search", None),
        ("POST", "/api/v1/workflows/bob/tuned/versions/v1/yank", {"reason": "Replaced"}),
        ("DELETE", "/api/v1/workflows/bob/tuned/versions/v1/yank", None),
    ],
)
async def test_workflow_search_and_withdrawal_require_a_session(
    client: httpx.AsyncClient, method: str, path: str, body: object
) -> None:
    response = await client.request(method, path, json=body, headers=ORIGIN)
    assert response.status_code == 401


async def test_check_uses_the_saved_and_staged_path_list(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    files = acme.state.repos[("unicon", "classic.workflow")].files
    missing = await client.post(
        "/api/v1/workflows/check", json={"request": CLASSIC_REQUEST, "paths": []}, headers=ORIGIN
    )
    staged = await client.post(
        "/api/v1/workflows/check",
        json={"request": CLASSIC_REQUEST, "paths": list(files)},
        headers=ORIGIN,
    )
    assert missing.status_code == 200, missing.text
    assert any("diff/" in problem["message"] for problem in missing.json()["problems"])
    assert staged.json() == {"problems": [], "warnings": [], "pipes": []}


@pytest.mark.parametrize("paths", [["x" * 1025], ["x"] * 10_001])
async def test_check_refuses_excessive_path_lists_before_reading_workflows(
    client: httpx.AsyncClient, acme: FakeAdapters, paths: list[str]
) -> None:
    await sign_in_as(client, acme, 8)
    response = await client.post(
        "/api/v1/workflows/check",
        json={"request": {"steps": []}, "paths": paths},
        headers=ORIGIN,
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_check_path_limits_accept_the_boundary() -> None:
    from unicon.http.schemas.workflows import CheckDefinition

    assert len(CheckDefinition(request={}, paths=["x" * 1024] * 10_000).paths or []) == 10_000
    assert CheckDefinition(request={}).paths is None

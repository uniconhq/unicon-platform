"""The one guard in front of every route under an org: an organiser's role, or
the contest or task a contestant sees. Every route under an org and every route
needing no session is listed here, so a route added without the guard, or that
forgets the session, is caught the day it exists.
"""

from typing import Any

import httpx
import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.routing import compile_path

from tests.conftest import served_routes
from tests.http.integration.conftest import (
    ACME,
    CONTEST,
    ORG,
    ORIGIN,
    SPRING,
    SUM,
    TASK,
    add_task,
    run_contest,
    sign_in_as,
)
from unicon.domain.errors import Unavailable
from unicon.domain.ids import ContestId
from unicon.domain.roles import Role, Scope
from unicon.http.deps import current_session
from unicon.http.main import create_app
from unicon.testing import FakeAdapters, Setup, register_contestant

BELOW = {Role.ADMIN: Role.MANAGER, Role.MANAGER: Role.OBSERVER, Role.OBSERVER: None}
CAROL = {"username": "carol", "role": "observer"}
NEW_FILE = {"encoding": "utf-8", "content": "note\n", "token": None}
ROLLBACK = {"version": "nowhere", "token": None}
DOWNLOADS = "/-/downloads/acme/spring/sum"
NO_GRADING = "0192f4a4-7b7e-7000-8000-000000000001"
TEXT = {"title": "Welcome", "body": "Good luck."}
NOTE = TEXT | {"idempotency_key": "one-press-of-the-button"}
EDIT = TEXT | {"seen": TEXT}
PROFILE = {"description": "Acme", "seen": {"display_name": None, "description": "Acme"}}
COMMENT = {"body": "Yes.", "idempotency_key": "one-press-of-the-button"}
INVITE = {"grants": "observer", "username": "carol"}
NAME = {"name": "Adders"}
MOVE = {"to": "0192f4a4-7b7e-7000-8000-000000000002"}
SECONDS = {"seconds": 60}
CONTESTANT = f"{CONTEST}/organise/contestants/{NO_GRADING}"
CANCEL = {"reason": "Not counted."}
MARK = {"value": "review", "mark": "5", "seen": None}
ASKER = "contestant" + "0" * 31 + "1"
"""An asker as a question names one: a contestant's desk."""
PREVIEW = {"show": {}, "moment": "always"}
UPLOAD = {"input": "code", "filename": "main.py", "size": 1, "sha256": "0" * 64}
SUBMIT: dict[str, Any] = {"idempotency_key": "one-press-of-the-button", "inputs": {}}
QUESTION = COMMENT | {"title": "Input"}
OWN_CONTESTANT = "the caller's own contestant is theirs in a contest hidden from them too"
UNDER_THE_LOCK = "the contest is read under the lock the marks are counted under"
ARCHIVED_BOARDS = "an archived contest's leaderboard for everyone is read by who cannot see it"
SESSION_ONLY = {
    "createOrg": "it is under no org yet",
    "listQuestionInbox": "it lists the contests of the org the caller observes",
    "getMyEntry": OWN_CONTESTANT,
    "inviteIntoMyContestant": OWN_CONTESTANT,
    "withdrawMyContestantsInvite": OWN_CONTESTANT,
    "leaveMyContestant": OWN_CONTESTANT,
    "renameMyContestant": OWN_CONTESTANT,
    "listLeaderboards": ARCHIVED_BOARDS,
    "getLeaderboard": ARCHIVED_BOARDS,
    "markSubmission": UNDER_THE_LOCK,
    "unmarkSubmission": UNDER_THE_LOCK,
}
"""Why no guard stands in front of a route that asks only for a session; the
action behind it checks what the caller may do."""
OPEN_UNDER_ORGS = {
    "getTaskPublicFile",
    "listTaskShownInputFiles",
    "listTaskRunInputFiles",
    "downloadTaskShownInput",
    "downloadTaskRunInput",
}
"""The routes under an org that need no session, since they answer a visitor
what the contest makes public, and a signed-in caller what they may read."""

ROUTES: list[tuple[str, str, dict[str, Any] | None, Role, Scope]] = [
    ("PATCH", ORG, PROFILE, Role.ADMIN, ACME),
    ("GET", f"{ORG}/machines", None, Role.ADMIN, ACME),
    ("POST", f"{ORG}/machines", None, Role.ADMIN, ACME),
    ("DELETE", f"{ORG}/machines/1", None, Role.ADMIN, ACME),
    ("GET", f"{ORG}/roles", None, Role.OBSERVER, ACME),
    ("POST", f"{ORG}/roles", CAROL, Role.MANAGER, ACME),
    ("DELETE", f"{ORG}/roles/20", None, Role.MANAGER, ACME),
    ("POST", f"{ORG}/contests", {"name": "autumn"}, Role.MANAGER, ACME),
    ("GET", CONTEST, None, Role.OBSERVER, SPRING),
    ("GET", f"{CONTEST}/roles", None, Role.OBSERVER, SPRING),
    ("POST", f"{CONTEST}/roles", CAROL, Role.MANAGER, SPRING),
    ("DELETE", f"{CONTEST}/roles/20", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/tasks", {"name": "product"}, Role.MANAGER, SPRING),
    ("GET", f"{CONTEST}/organise/contestants", None, Role.OBSERVER, SPRING),
    ("POST", f"{CONTESTANT}/approve", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTESTANT}/reject", {"reason": "No."}, Role.MANAGER, SPRING),
    ("POST", f"{CONTESTANT}/reopen", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTESTANT}/remove", None, Role.MANAGER, SPRING),
    ("PUT", f"{CONTESTANT}/extension", SECONDS, Role.MANAGER, SPRING),
    ("PUT", f"{CONTESTANT}/name", NAME, Role.MANAGER, SPRING),
    ("DELETE", CONTESTANT, None, Role.MANAGER, SPRING),
    ("DELETE", f"{CONTESTANT}/members/20", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTESTANT}/members/20/move", MOVE, Role.MANAGER, SPRING),
    ("GET", f"{CONTEST}/tree", None, Role.OBSERVER, SPRING),
    ("GET", f"{CONTEST}/files/contest.yaml", None, Role.OBSERVER, SPRING),
    ("GET", f"{CONTEST}/history", None, Role.OBSERVER, SPRING),
    ("GET", f"{CONTEST}/settings", None, Role.OBSERVER, SPRING),
    ("PUT", f"{CONTEST}/settings", {"values": {}, "token": None}, Role.MANAGER, SPRING),
    ("PUT", f"{CONTEST}/files/notes.md", NEW_FILE, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/files/notes.md/rollback", ROLLBACK, Role.MANAGER, SPRING),
    ("GET", TASK, None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/workflow-form", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/publications", None, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/show-preview", PREVIEW, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/show-hidden", {"show": {}}, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/save", {"changes": []}, Role.MANAGER, SUM),
    ("POST", f"{TASK}/restore", {"version": "0" * 40}, Role.MANAGER, SUM),
    ("GET", f"{CONTEST}/organise/tasks/unlisted", None, Role.MANAGER, SPRING),
    ("POST", f"{TASK}/take-out", {"confirmed": "withdraw"}, Role.MANAGER, SPRING),
    ("POST", f"{TASK}/put-back", None, Role.MANAGER, SPRING),
    ("GET", f"{TASK}/roles", None, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/roles", CAROL, Role.MANAGER, SUM),
    ("DELETE", f"{TASK}/roles/20", None, Role.MANAGER, SUM),
    ("GET", f"{TASK}/tree", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/files/task.yaml", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/history", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/request", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/preparation", None, Role.MANAGER, SUM),
    ("GET", f"{TASK}/gradings", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/gradings/queue", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/organise/submissions/1", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/organise/submissions/1/files", None, Role.OBSERVER, SUM),
    ("GET", f"{TASK}/organise/submissions/1/texts/out/log", None, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/organise/submissions/1/entries", MARK, Role.MANAGER, SUM),
    ("GET", f"{TASK}/organise/queue", None, Role.OBSERVER, SUM),
    (
        "POST",
        f"{TASK}/organise/part-uploads",
        {"path": "data.bin", "size": 1, "sha256": "0" * 64},
        Role.MANAGER,
        SUM,
    ),
    ("GET", f"{TASK}/organise/part-uploads", None, Role.MANAGER, SUM),
    ("GET", f"{TASK}/organise/part-uploads/{NO_GRADING}", None, Role.MANAGER, SUM),
    (
        "POST",
        f"{TASK}/organise/part-uploads/{NO_GRADING}/sign",
        {"numbers": [1]},
        Role.MANAGER,
        SUM,
    ),
    ("POST", f"{TASK}/organise/part-uploads/{NO_GRADING}/finish", {"parts": []}, Role.MANAGER, SUM),
    ("DELETE", f"{TASK}/organise/part-uploads/{NO_GRADING}", None, Role.MANAGER, SUM),
    ("POST", f"{TASK}/gradings/{NO_GRADING}/cancel", CANCEL, Role.MANAGER, SUM),
    ("POST", f"{TASK}/gradings/{NO_GRADING}/retry", None, Role.MANAGER, SUM),
    ("POST", f"{TASK}/gradings/{NO_GRADING}/score-again", None, Role.MANAGER, SUM),
    ("POST", f"{TASK}/rejudge", None, Role.MANAGER, SUM),
    ("POST", f"{TASK}/results/release", {}, Role.MANAGER, SUM),
    ("GET", f"{CONTEST}/freeze", None, Role.OBSERVER, SPRING),
    ("POST", f"{CONTEST}/freeze/end", {}, Role.MANAGER, SPRING),
    ("POST", f"{TASK}/results/hide", {}, Role.MANAGER, SUM),
    ("POST", f"{TASK}/regrades/{NO_GRADING}/dismiss", None, Role.MANAGER, SUM),
    ("GET", f"{TASK}/regrades/{NO_GRADING}", None, Role.MANAGER, SUM),
    ("GET", f"{CONTEST}/announcements", None, Role.OBSERVER, SPRING),
    ("POST", f"{CONTEST}/announcements", NOTE, Role.MANAGER, SPRING),
    ("PATCH", f"{CONTEST}/announcements/1", EDIT, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/announcements/1/close", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/announcements/1/reopen", None, Role.MANAGER, SPRING),
    ("GET", f"{TASK}/announcements", None, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/announcements", NOTE, Role.MANAGER, SUM),
    ("PATCH", f"{TASK}/announcements/1", EDIT, Role.MANAGER, SUM),
    ("POST", f"{TASK}/announcements/1/close", None, Role.MANAGER, SUM),
    ("POST", f"{TASK}/announcements/1/reopen", None, Role.MANAGER, SUM),
    ("GET", f"{CONTEST}/organise/questions", None, Role.OBSERVER, SPRING),
    ("POST", f"{CONTEST}/organise/questions/{ASKER}/1/replies", COMMENT, Role.MANAGER, SPRING),
    ("PUT", f"{CONTEST}/organise/questions/{ASKER}/1/answered", None, Role.MANAGER, SPRING),
    ("DELETE", f"{CONTEST}/organise/questions/{ASKER}/1/answered", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/organise/questions/{ASKER}/1/announcement", TEXT, Role.MANAGER, SPRING),
    ("GET", f"{ORG}/invites", None, Role.OBSERVER, ACME),
    ("POST", f"{ORG}/invites", INVITE, Role.MANAGER, ACME),
    ("POST", f"{ORG}/invites/{NO_GRADING}/send-again", None, Role.MANAGER, ACME),
    ("POST", f"{ORG}/invites/{NO_GRADING}/withdraw", None, Role.MANAGER, ACME),
    ("GET", f"{CONTEST}/invites", None, Role.OBSERVER, SPRING),
    ("POST", f"{CONTEST}/invites", INVITE, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/invites/{NO_GRADING}/send-again", None, Role.MANAGER, SPRING),
    ("POST", f"{CONTEST}/invites/{NO_GRADING}/withdraw", None, Role.MANAGER, SPRING),
    ("GET", f"{TASK}/invites", None, Role.OBSERVER, SUM),
    ("POST", f"{TASK}/invites", INVITE, Role.MANAGER, SUM),
    ("POST", f"{TASK}/invites/{NO_GRADING}/send-again", None, Role.MANAGER, SUM),
    ("POST", f"{TASK}/invites/{NO_GRADING}/withdraw", None, Role.MANAGER, SUM),
    ("GET", f"{DOWNLOADS}/versions/{'0' * 40}/task.yaml", None, Role.OBSERVER, SUM),
    ("GET", f"{DOWNLOADS}/contestants/{NO_GRADING}/1/files/code/main.py", None, Role.OBSERVER, SUM),
]
ANY_ROLE: list[tuple[str, Scope]] = [
    (ORG, ACME),
    (f"{CONTEST}/gradings", SPRING),
    (f"{CONTEST}/gradings/queue", SPRING),
    (f"{CONTEST}/gradings/regrades", SPRING),
]
"""The reads open to anyone holding a role at the scope or at anything in it,
each a GET."""
LISTS: list[tuple[str, Scope]] = [
    (f"{ORG}/contests", ACME),
    (f"{CONTEST}/tasks", SPRING),
    (f"{CONTEST}/organise/tasks", SPRING),
]
"""The lists that answer anyone signed in with the ones they hold a role
in, none for someone holding none, each a GET."""
SEEN: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", f"{CONTEST}/home", None),
    ("GET", f"{CONTEST}/home/announcements", None),
    ("POST", f"{CONTEST}/contestants", {}),
    ("GET", f"{CONTEST}/questions", None),
    ("POST", f"{CONTEST}/questions", QUESTION),
    ("POST", f"{CONTEST}/questions/1/comments", COMMENT),
    ("GET", f"{TASK}/page", None),
    ("GET", f"{TASK}/page/announcements", None),
    ("POST", f"{TASK}/uploads", UPLOAD),
    ("POST", f"{TASK}/uploads/{NO_GRADING}/complete", None),
    ("GET", f"{TASK}/submissions", None),
    ("POST", f"{TASK}/submissions", SUBMIT),
    ("GET", f"{TASK}/submissions/1", None),
    ("GET", f"{TASK}/submissions/1/files", None),
    ("GET", f"{TASK}/submissions/1/text?name=log", None),
    ("GET", f"{TASK}/submissions/1/runs/all/1/inputs/input", None),
    ("GET", f"{TASK}/marks", None),
    ("GET", f"{DOWNLOADS}/1/files/code/main.py", None),
    ("GET", f"{DOWNLOADS}/1/runs/all/1/inputs/input", None),
]
"""The contestants' routes, open to anyone who sees the contest or the task."""
SEEN_OF_TASK = [each for each in SEEN if each[1].startswith((TASK, DOWNLOADS))]
TOLD_WITHDRAWN = {
    f"POST {TASK}/uploads",
    f"POST {TASK}/uploads/{NO_GRADING}/complete",
    f"POST {TASK}/submissions",
}
"""The routes of a task a submit goes through, which say that it is withdrawn."""
EACH_SEEN = pytest.mark.parametrize(
    ("method", "path", "body"),
    SEEN,
    ids=[f"{method} {path.removeprefix(CONTEST)}" for method, path, _ in SEEN],
)
EACH_SEEN_OF_TASK = pytest.mark.parametrize(
    ("method", "path", "body"),
    SEEN_OF_TASK,
    ids=[f"{method} {path.removeprefix(TASK)}" for method, path, _ in SEEN_OF_TASK],
)
NOT_THERE = ("There is no such contest.", "There is no such task.")
EACH_LIST = pytest.mark.parametrize(
    ("path", "scope"), LISTS, ids=[path.removeprefix(ORG) for path, _ in LISTS]
)
INSIDE = {ACME: [ACME, SPRING, SUM], SPRING: [SPRING, SUM]}
EACH_OPEN_ROUTE = pytest.mark.parametrize(
    ("path", "scope"), ANY_ROLE, ids=[path.removeprefix(ORG) or "/" for path, _ in ANY_ROLE]
)
EACH_ROUTE = pytest.mark.parametrize(
    ("method", "path", "body", "role", "scope"),
    ROUTES,
    ids=[f"{method} {path.removeprefix(ORG) or '/'}" for method, path, *_ in ROUTES],
)
SCOPES = pytest.mark.parametrize(
    ("scope", "path"),
    [(ACME, ORG), (SPRING, CONTEST), (SUM, TASK)],
    ids=["org", "contest", "task"],
)


def test_every_route_under_an_org_is_guarded_and_in_the_table() -> None:
    under_orgs = [
        (compile_path(path)[0], route)
        for path, route in served_routes(create_app())
        if path.startswith(("/api/v1/orgs", "/-/downloads/{org}"))
    ]
    guarded = {route.operation_id for _, route in under_orgs if _is_guarded(route)}
    tables = [(method, path) for method, path, *_ in ROUTES] + [
        ("GET", path) for path, _ in [*ANY_ROLE, *LISTS]
    ]
    tables += [(method, path.partition("?")[0]) for method, path, _ in SEEN]
    listed = {
        route.operation_id
        for method, path in tables
        for pattern, route in under_orgs
        if route.methods == {method} and pattern.fullmatch(path)
    }

    assert len(listed) == len(tables)
    assert guarded == listed
    assert {route.operation_id for _, route in under_orgs} == (
        guarded | SESSION_ONLY.keys() | OPEN_UNDER_ORGS
    )


NO_SESSION = {
    "getHealth",
    "getReadiness",
    "getServerTime",
    "startLogin",
    "completeLogin",
    "getRegisterUrl",
    "getForgejoUrl",
    "receiveForgejoEvent",
    "listPublicContests",
    "getPublicContest",
    "getPublicStatement",
    "getTaskPublicFile",
    "listTaskShownInputFiles",
    "listTaskRunInputFiles",
    "listPublicLeaderboards",
    "getPublicLeaderboard",
    "listBlocks",
    "downloadTaskShownInput",
    "downloadTaskRunInput",
}


def test_every_route_needing_no_session_is_in_the_list() -> None:
    open_routes = {
        route.operation_id
        for _, route in served_routes(create_app())
        if not _needs_session(route.dependant)
    }

    assert open_routes == NO_SESSION


def _needs_session(dependant: Dependant) -> bool:
    return any(
        dependency.call is current_session or _needs_session(dependency)
        for dependency in dependant.dependencies
    )


def _is_guarded(route: APIRoute) -> bool:
    return any(
        (dependency.call.__module__, dependency.call.__name__) == ("unicon.http.guard", "guard")
        for dependency in route.dependant.dependencies
        if dependency.call is not None
    )


async def _as_bob(
    client: httpx.AsyncClient, fake: FakeAdapters, role: Role | None, scope: Scope
) -> None:
    if role is not None:
        await fake.orgs.grant_role(8, scope, role)
    await sign_in_as(client, fake, 8)


async def _call(
    client: httpx.AsyncClient, method: str, path: str, body: dict[str, Any] | None
) -> httpx.Response:
    return await client.request(method, path, json=body, headers=ORIGIN)


@EACH_ROUTE
async def test_a_caller_just_below_the_role_is_refused_at_the_routes_scope(
    client: httpx.AsyncClient,
    world: FakeAdapters,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    role: Role,
    scope: Scope,
) -> None:
    await _as_bob(client, world, BELOW[role], scope)

    refused = await _call(client, method, path, body)

    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "forbidden"
    assert refused.json()["detail"] == (
        f"This needs the {role.value} role at {scope.name}. Ask an admin of {scope.name} if "
        "you need it."
    )


@EACH_ROUTE
async def test_a_caller_holding_the_role_is_admitted(
    client: httpx.AsyncClient,
    world: FakeAdapters,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    role: Role,
    scope: Scope,
) -> None:
    await _as_bob(client, world, role, scope)

    admitted = await _call(client, method, path, body)

    assert admitted.status_code not in (401, 403), admitted.text


@EACH_SEEN
async def test_a_contest_or_task_hidden_from_the_caller_answers_as_one_that_is_not_there(
    client: httpx.AsyncClient,
    world: FakeAdapters,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    await run_contest(client, visibility="hidden")
    await _as_bob(client, world, None, SPRING)

    hidden = await _call(client, method, path, body)
    missing = await _call(client, method, path.replace("/spring", "/nowhere"), body)

    assert hidden.status_code == 404, hidden.text
    assert hidden.json() == missing.json()
    assert hidden.json()["detail"] in NOT_THERE


@EACH_SEEN_OF_TASK
async def test_a_task_not_released_yet_answers_as_one_that_is_not_there(
    client: httpx.AsyncClient,
    world: FakeAdapters,
    held_setup: Setup,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    await run_contest(client)
    await add_task(client, world, "product")
    await register_contestant(held_setup, ContestId("acme/spring"), 8)
    await _as_bob(client, world, None, SPRING)

    waiting = await _call(client, method, path.replace("/sum", "/product"), body)
    missing = await _call(client, method, path.replace("/sum", "/nowhere"), body)

    assert waiting.status_code == 404, waiting.text
    assert waiting.json() == missing.json()
    assert waiting.json()["detail"] == NOT_THERE[1]


@EACH_SEEN_OF_TASK
async def test_a_withdrawn_task_answers_as_one_not_there_but_where_a_submit_is_told(
    client: httpx.AsyncClient,
    entered: FakeAdapters,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    [settings] = [repo for repo in entered.state.repos.values() if "contest.yaml" in repo.files]
    listed = b"- id: sum\n"
    assert listed in settings.files["contest.yaml"]
    settings.files["contest.yaml"] = settings.files["contest.yaml"].replace(
        listed, listed + b"  withdrawn: true\n"
    )

    answer = await _call(client, method, path, body)

    told = f"{method} {path}" in TOLD_WITHDRAWN
    assert (answer.status_code == 404 and NOT_THERE[1] in answer.text) is not told, answer.text


@EACH_SEEN
async def test_a_hidden_contest_lets_in_organisers_and_contestants_and_shows_one_waiting_no_task(
    client: httpx.AsyncClient,
    world: FakeAdapters,
    held_setup: Setup,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    await run_contest(client, visibility="hidden")
    contest = ContestId("acme/spring")
    await register_contestant(held_setup, contest, 8)
    await register_contestant(held_setup, contest, 20, status="pending")

    for user_id, turned_away in (
        (7, False),
        (8, False),
        (20, (method, path, body) in SEEN_OF_TASK),
    ):
        await sign_in_as(client, world, user_id)
        answer = await _call(client, method, path, body)
        refused = any(f'"detail":"{words}"' in answer.text for words in NOT_THERE)
        assert refused is turned_away, (user_id, answer.text)


@EACH_OPEN_ROUTE
async def test_an_open_read_is_refused_to_a_caller_holding_no_role_in_its_scope(
    client: httpx.AsyncClient, world: FakeAdapters, path: str, scope: Scope
) -> None:
    await _as_bob(client, world, None, scope)

    refused = await client.get(path)

    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "forbidden"
    assert refused.json()["detail"] == (
        f"This needs a role at {scope.name} or at something in it. Ask an admin of "
        f"{scope.name} if you need one."
    )


@EACH_OPEN_ROUTE
async def test_an_open_read_admits_a_role_at_its_scope_or_anything_in_it(
    client: httpx.AsyncClient, world: FakeAdapters, path: str, scope: Scope
) -> None:
    for user_id, inside in enumerate(INSIDE[scope], start=30):
        world.add_user(user_id, f"holder{user_id}")
        await world.orgs.grant_role(user_id, inside, Role.OBSERVER)
        await sign_in_as(client, world, user_id)

        admitted = await client.get(path)

        assert admitted.status_code == 200, (inside, admitted.text)


@EACH_OPEN_ROUTE
async def test_an_open_read_needs_a_session(
    client: httpx.AsyncClient, world: FakeAdapters, path: str, scope: Scope
) -> None:
    client.cookies.clear()

    refused = await client.get(path)

    assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")


@EACH_OPEN_ROUTE
async def test_an_open_read_reads_an_observers_roles_once(
    client: httpx.AsyncClient, world: FakeAdapters, path: str, scope: Scope
) -> None:
    await _as_bob(client, world, Role.OBSERVER, scope)

    world.reset_calls()
    await client.get(path)

    assert len(world.calls_to("roles_of")) == 1


@SCOPES
async def test_a_higher_role_at_the_org_reaches_every_scope(
    client: httpx.AsyncClient, world: FakeAdapters, scope: Scope, path: str
) -> None:
    await _as_bob(client, world, Role.ADMIN, ACME)

    granted = await client.post(f"{path}/roles", json=CAROL, headers=ORIGIN)

    assert granted.status_code == 204
    assert 20 in world.state.orgs["acme"].roles[(scope, Role.OBSERVER)]


@EACH_LIST
async def test_a_list_answers_a_caller_holding_no_role_in_its_scope_with_none(
    client: httpx.AsyncClient, world: FakeAdapters, path: str, scope: Scope
) -> None:
    await _as_bob(client, world, None, scope)

    answer = await client.get(path)

    assert (answer.status_code, answer.json()) == (200, [])


@EACH_LIST
async def test_a_list_needs_a_session(
    client: httpx.AsyncClient, world: FakeAdapters, path: str, scope: Scope
) -> None:
    client.cookies.clear()

    refused = await client.get(path)

    assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")


async def test_a_role_at_a_task_alone_lists_its_contest_and_task_and_is_told_them(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await _as_bob(client, world, Role.ADMIN, SUM)

    contests = await client.get(f"{ORG}/contests")
    tasks = await client.get(f"{CONTEST}/tasks")
    standings = await client.get(f"{CONTEST}/organise/tasks")
    me = (await client.get("/api/v1/me")).json()

    assert [contest["name"] for contest in contests.json()] == ["spring"]
    assert tasks.json() == [{"name": "sum", "may_manage": True}]
    assert [standing["task"]["name"] for standing in standings.json()] == ["sum"]
    assert me["contests"] == [{"org": "acme", "contest": "spring", "task": None}]
    assert me["tasks"] == [{"org": "acme", "contest": "spring", "task": "sum"}]


async def test_a_role_at_a_narrower_scope_does_not_reach_up(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await _as_bob(client, world, Role.ADMIN, SUM)

    assert (await client.get(f"{CONTEST}/roles")).status_code == 403
    assert (await client.get(f"{ORG}/roles")).status_code == 403
    assert (await client.get(f"{CONTEST}/tasks/other/roles")).status_code == 403


@SCOPES
async def test_the_roles_are_read_once_per_request(
    client: httpx.AsyncClient, world: FakeAdapters, scope: Scope, path: str
) -> None:
    await _as_bob(client, world, Role.MANAGER, scope)

    world.reset_calls()
    await client.get(f"{path}/roles")
    assert len(world.calls_to("roles_of")) == 1

    world.reset_calls()
    await client.post(f"{path}/roles", json=CAROL, headers=ORIGIN)
    assert len(world.calls_to("roles_of")) == 1


async def test_a_guarded_route_needs_a_session(client: httpx.AsyncClient) -> None:
    refused = await client.get(f"{ORG}/roles")

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"


async def test_an_open_read_is_unavailable_when_forgejo_drops_before_the_roles(
    client: httpx.AsyncClient, world: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A role held only inside the scope is found among the person's roles;
    a Forgejo that drops then is no refusal but Forgejo not answering."""
    world.add_user(30, "holder30")
    await world.orgs.grant_role(30, Scope("acme", "spring", "sum"), Role.OBSERVER)
    await sign_in_as(client, world, 30)

    async def dropped(as_: Any) -> Any:
        raise Unavailable("Forgejo dropped")

    monkeypatch.setattr(world.orgs, "roles_of", dropped)

    answered = await client.get(f"{CONTEST}/gradings")

    assert (answered.status_code, answered.json()["code"]) == (503, "forgejo_unavailable")

"""The app over a real Postgres and the in-memory git host, the way
`UNICON_GIT_HOST=fake` runs it. The test holds Unicon's setup through
`held_setup`, so the app is served without its lifespan, which would start
Unicon a second time.
"""

import asyncio
import hashlib
import io
import json
import re
import zipfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from weakref import WeakKeyDictionary

import httpx
import pytest
import yaml
from fastapi import FastAPI

from unicon.cli import main
from unicon.domain.roles import Scope
from unicon.domain.uploads import Door
from unicon.http.downloads import attachment
from unicon.http.main import create_app
from unicon.services import grading, orgs
from unicon.testing import (
    APP_URL,
    FakeAdapters,
    FakeClock,
    MachineStep,
    PipelineId,
    Setup,
    machine_steps,
    request_text,
    seed_classic,
    start_classic,
)

ORIGIN = {"Origin": APP_URL}
ORG = "/api/v1/orgs/acme"
CONTEST = f"{ORG}/contests/spring"
TASK = f"{CONTEST}/tasks/sum"
ACME = Scope("acme")
SPRING = Scope("acme", "spring")
SUM = Scope("acme", "spring", "sum")
BUILT_FILES = frozenset({".forgejo/workflows/main.yml", "values.yaml"})

COMPILE_LOG = "SyntaxError: '(' was never closed"
SOLUTION_LOG = "built the solution"
CHECKER_LOG = "built the checker"
"""The log of a source that compiles given a manifest or built at the save:
the classic workflow's compare."""

Command = Callable[[list[str]], Awaitable[int]]


@pytest.fixture(scope="session")
def built_app() -> FastAPI:
    """Built once for the process: building it reads no setting and keeps
    nothing of a test, and takes about a second, most of it making the
    OpenAPI document. Its Origin check keeps the public URL it first reads,
    which every test shares.
    """
    return create_app()


@pytest.fixture
def app(held_setup: object, built_app: FastAPI) -> FastAPI:
    return built_app


@asynccontextmanager
async def starting(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """The app started and stopped as a server does it, on the test's setup,
    which outlives both.
    """

    async def stay() -> None: ...

    monkeypatch.setattr("unicon.runtime.setup.start", lambda **_: None)
    monkeypatch.setattr("unicon.runtime.setup.stop", stay)
    async with app.router.lifespan_context(app):
        yield


@dataclass
class Machines:
    fake: FakeAdapters
    setup: Setup

    def waiting(self, pipelines: tuple[str, ...]) -> list[PipelineId]:
        """In the order they were started; a save's is the one with no submission."""
        return [
            run
            for run, found in self.fake.ci.pipelines.items()
            if found.started is None
            and ("grading" if found.dispatch.submission else "save") in pipelines
        ]


MACHINES: WeakKeyDictionary[httpx.AsyncClient, Machines] = WeakKeyDictionary()


@pytest.fixture
async def client(
    app: FastAPI, fake: FakeAdapters, held_setup: Setup
) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=APP_URL) as client:
        MACHINES[client] = Machines(fake, held_setup)
        yield client


Written = dict[str, bytes]
"""What a step's artifact holds: its `outputs.json` and its files, by path."""


async def run_pipelines(
    client: httpx.AsyncClient,
    verdict: str = "accepted",
    pipelines: tuple[str, ...] = ("save", "grading"),
) -> None:
    """Every run of the kinds `pipelines` names not yet begun, run to its
    end, and any run that starts in turn. The step that compiles the
    contestant's code ends `compile_error` when `verdict` is that; a later step
    finishes with `verdict` and a score of 1 when that is `accepted`, else 0,
    and does only the runs every earlier step finished. Starts made in the
    background, a rejudge's, land first.
    """
    machines = MACHINES[client]
    await machines.setup.settle()
    while waiting := machines.waiting(pipelines):
        run = waiting[0]
        await end_run(client, run, await written_by(machines, run, verdict))


async def written_by(machines: Machines, run: PipelineId, verdict: str) -> dict[str, Written]:
    written: dict[str, Written] = {}
    finished: set[str] | None = None
    for step in await machine_steps(
        machines.setup, machines.fake.ci.pipelines[run].dispatch.grading
    ):
        if step.runs is None:
            outputs = {"outcome": "finished", "log": CHECKER_LOG}
            written[step.step] = _outputs({"schema_version": 6, "outputs": outputs})
            continue
        runs = [each for each in step.runs if finished is None or each in finished]
        if not runs:
            written[step.step] = {"skipped": b""}
            continue
        files: dict[str, bytes] = {}
        batch: list[dict[str, Any]] = [
            {"run": each, "outputs": _item(step, each, verdict, files)} for each in runs
        ]
        written[step.step] = _outputs({"schema_version": 6, "batch": batch}) | files
        finished = {entry["run"] for entry in batch if entry["outputs"]["outcome"] == "finished"}
    return written


def _item(step: MachineStep, run: str, verdict: str, files: dict[str, bytes]) -> dict[str, Any]:
    if step.compiles and verdict == "compile_error":
        return {"outcome": "compile_error", "log": COMPILE_LOG}
    files[f"out/{run}/output/stdout"] = b"3\n"
    ran: dict[str, Any] = {
        "outcome": "finished",
        "ended": "finished",
        "log": SOLUTION_LOG if step.compiles else CHECKER_LOG,
        "output": {"folder": f"out/{run}/output"},
        "time_ms": 12,
        "wall_time_ms": 15,
        "memory_kb": 2048,
    }
    if not step.compiles:
        ran |= {"verdict": verdict, "score": int(verdict == "accepted")}
    return ran


def _outputs(document: object) -> Written:
    return {"outputs.json": json.dumps(document).encode()}


async def end_run(
    client: httpx.AsyncClient, run: PipelineId, steps: dict[str, Written], *, swept: bool = True
) -> None:
    """Ends with the sweep, which reads the run, unless `swept` is false."""
    ci = MACHINES[client].fake.ci
    ci.begin(run)
    for step, files in steps.items():
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zipped:
            for path, content in files.items():
                zipped.writestr(path, content)
        # An artifact's name may not hold `/`.
        ci.upload(run, f"out-{step.replace('/', '.')}", archive.getvalue())
    ci.end(run)
    if swept:
        await grading.sweep()
    await MACHINES[client].setup.settle()


STUCK = timedelta(hours=2)
"""Past every clock a grading waiting for its run keeps."""


async def stuck(client: httpx.AsyncClient, clock: FakeClock) -> None:
    """Every run no machine took cancelled by the CI, as its own timeout
    for waiting jobs does, the clock moved past every clock a grading waits
    by, and the sweep run."""
    await MACHINES[client].setup.settle()
    MACHINES[client].fake.ci.abandon()
    await swept(client, clock, STUCK)


async def swept(client: httpx.AsyncClient, clock: FakeClock, later: timedelta) -> None:
    clock.advance(later)
    await grading.sweep()
    await MACHINES[client].setup.settle()


@pytest.fixture
def unicon(held_setup: Setup, monkeypatch: pytest.MonkeyPatch) -> Command:
    """`unicon` as the operator runs it, over the test's Unicon. Starting
    finds the test's setup already held, stopping stops that setup on the
    command's own loop, and logging is left to pytest. The command runs its
    own event loop, so it runs on a thread of its own beside the test's.
    """
    monkeypatch.setattr("unicon.runtime.setup.start", lambda **options: None)
    monkeypatch.setattr("unicon.runtime.setup.stop", held_setup.stop)
    monkeypatch.setattr("unicon.log.setup", lambda: None)

    async def run(argv: list[str]) -> int:
        return await asyncio.to_thread(main, argv)

    return run


async def sign_in(
    client: httpx.AsyncClient, fake: FakeAdapters, next_path: str = "/"
) -> httpx.Response:
    """Returns the callback response, which carries the session cookie; every
    request after it says the page was opened for whoever signed in.
    """
    started = await client.get("/api/v1/auth/login", params={"next": next_path})
    assert started.status_code == 302
    client.headers["X-Unicon-User"] = str(fake.signed_in_user_id)
    return await client.get(fake.consent_redirect(started.headers["location"]))


def query_of(response: httpx.Response) -> dict[str, list[str]]:
    return parse_qs(urlsplit(response.headers["location"]).query)


async def sign_in_as(client: httpx.AsyncClient, fake: FakeAdapters, user_id: int) -> None:
    fake.signed_in_user_id = user_id
    await sign_in(client, fake)


@pytest.fixture
async def acme(fake: FakeAdapters, held_setup: Setup) -> FakeAdapters:
    """acme, made the operator's way with ada (7) its admin, and the classic
    workflow public at the fake.
    """
    await orgs.create_by_operator("acme", description="Acme", admin_username="ada")
    await seed_classic(fake)
    fake.reset_calls()
    return fake


@pytest.fixture
async def sum_task(
    client: httpx.AsyncClient, acme: FakeAdapters, held_setup: Setup
) -> FakeAdapters:
    """acme/spring and acme/spring/sum made through the routes, with ada signed
    in and the task a classic one, not yet saved.
    """
    await sign_in(client, acme)
    made = await client.post(f"{ORG}/contests", json={"name": "spring"}, headers=ORIGIN)
    assert made.status_code == 201, made.text
    made = await client.post(f"{CONTEST}/tasks", json={"name": "sum"}, headers=ORIGIN)
    assert made.status_code == 201, made.text
    await start_classic(acme, "acme/spring/sum", "sum")
    acme.reset_calls()
    return acme


@pytest.fixture
def world(sum_task: FakeAdapters) -> FakeAdapters:
    """Adds carol (20), holding nothing."""
    sum_task.add_user(20, "carol", name="Carol", avatar_url="http://forgejo.test/avatars/carol")
    return sum_task


async def read(client: httpx.AsyncClient, path: str) -> dict[str, Any]:
    answer = await client.get(path)
    assert answer.status_code == 200, answer.text
    body: dict[str, Any] = answer.json()
    return body


async def run_contest(client: httpx.AsyncClient, *, visibility: str = "signed-in") -> None:
    """acme/spring published and running around the fake clock. A contest
    opens only once each of its tasks is published with its statement
    written, so a draft's task is published first.
    """
    settings = await read(client, f"{CONTEST}/files/contest.yaml")
    if re.search(r"(?m)^state: draft$", settings["content"]):
        await publish(client)
        settings = await read(client, f"{CONTEST}/files/contest.yaml")
    content = re.sub(r"(?m)^start: .*$", "start: 2026-09-26T10:00:00Z", settings["content"])
    content = re.sub(r"(?m)^end: .*$", "end: 2026-09-26T15:00:00Z", content)
    content = re.sub(r"(?m)^state: .*$", "state: published", content)
    content = re.sub(r"(?m)^visibility: .*$", f"visibility: {visibility}", content)
    written = await client.put(
        f"{CONTEST}/files/contest.yaml",
        json={"encoding": "utf-8", "content": content, "token": settings["token"]},
        headers=ORIGIN,
    )
    assert written.status_code == 200, written.text


async def publish(client: httpx.AsyncClient, task: str = TASK) -> None:
    """Published by a save of its statement, confirmed, since a save asks
    first once the contest has started; a task already so, with no draft,
    stays as it is.
    """
    state = (await client.get(task)).json()
    if state["latest"] is not None and state["statement_written"] and not state["draft"]:
        return
    statement = await read(client, f"{task}/files/statement.md")
    saved = await client.post(
        f"{task}/save",
        json={
            "changes": [
                {
                    "path": "statement.md",
                    "encoding": "utf-8",
                    "content": "Add two numbers.\n",
                    "token": statement["token"],
                }
            ],
            "confirm": True,
        },
        headers=ORIGIN,
    )
    saved = await prepared(client, saved, task)
    assert "number" in saved.json(), saved.text
    await run_pipelines(client, pipelines=("save",))


async def add_task(client: httpx.AsyncClient, fake: FakeAdapters, name: str) -> str:
    """Held at the contest's end until scheduled."""
    made = await client.post(f"{CONTEST}/tasks", json={"name": name}, headers=ORIGIN)
    assert made.status_code == 201, made.text
    await start_classic(fake, f"acme/spring/{name}", name)
    return f"{CONTEST}/tasks/{name}"


async def edit_task(client: httpx.AsyncClient, old: str, new: str) -> None:
    current = await read(client, f"{TASK}/request")
    text = request_text(current["request"]).decode()
    assert old in text
    saved = await client.post(
        f"{TASK}/save",
        json={
            "request": {
                "request": yaml.safe_load(text.replace(old, new)),
                "token": current["token"],
            },
            "confirm": True,
        },
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    saved = await prepared(client, saved)
    assert "number" in saved.json(), saved.text
    await run_pipelines(client, pipelines=("save",))


async def enter(client: httpx.AsyncClient, fake: FakeAdapters, setup: Setup, user_id: int) -> str:
    """Leaves the client signed in as the user; returns the contestant's id."""
    await sign_in_as(client, fake, user_id)
    registered = await client.post(f"{CONTEST}/contestants", json={}, headers=ORIGIN)
    assert registered.status_code == 201, registered.text
    contestant: str = registered.json()["id"]
    await sign_in_as(client, fake, 7)
    approved = await client.post(
        f"{CONTEST}/organise/contestants/{contestant}/approve", headers=ORIGIN
    )
    assert approved.status_code == 200, approved.text
    await sign_in_as(client, fake, user_id)
    return contestant


@pytest.fixture
async def entered(
    client: httpx.AsyncClient, world: FakeAdapters, held_setup: Setup
) -> FakeAdapters:
    """carol (20) the approved contestant of a running acme/spring, signed
    in."""
    await run_contest(client, visibility="everyone")
    await publish(client)
    await enter(client, world, held_setup, 20)
    world.reset_calls()
    return world


async def contestant_of(client: httpx.AsyncClient) -> str:
    panel = await client.get(f"{CONTEST}/contestants/mine")
    assert panel.status_code == 200, panel.text
    contestant: str = panel.json()["contestant"]["id"]
    return contestant


async def upload(
    client: httpx.AsyncClient,
    fake: FakeAdapters,
    content: bytes,
    *,
    input: str = "code",
    filename: str = "main.py",
    part: int | None = None,
) -> dict[str, Any]:
    """A file uploaded the way the browser does: a slot, the bytes through
    the door, and the upload completed.
    """
    slot = await client.post(
        f"{TASK}/uploads",
        json={
            "input": input,
            "filename": filename,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "part": part,
        },
        headers=ORIGIN,
    )
    assert slot.status_code == 201, slot.text
    body = slot.json()
    if not body["ready"]:
        door = await client.get(
            "/-/uploads/door",
            headers={
                "X-Original-URI": f"/-/uploads/{body['id']}",
                "X-Upload-Length": str(len(content)),
            },
        )
        assert door.status_code == 204, door.text
        fake.uploads.send(
            door.headers["X-Forgejo-Path"], door.headers["X-Forgejo-Authorization"], content
        )
    completed = await client.post(f"{TASK}/uploads/{body['id']}/complete", headers=ORIGIN)
    assert completed.status_code == 200, completed.text
    upload: dict[str, Any] = completed.json()
    return upload


async def opened(client: httpx.AsyncClient, address: str, name: str | None = None) -> Door:
    """Where the proxy reads the download at `address`, saved as `name`, as
    the route's answer tells it. The proxy reads it only from a repository of
    the kind the answer names, and says the type itself."""
    answer = await client.get(address)
    assert answer.status_code == 200, answer.text
    assert answer.headers["X-Accel-Redirect"] == "@download"
    ending = {"submission": "sub", "task": "task", "workflow": "workflow"}
    repo = answer.headers["X-Forgejo-Path"].split("/")[5]
    assert repo.endswith(f".{ending[answer.headers['X-Forgejo-Kind']]}")
    assert "Content-Type" not in answer.headers
    if name is not None:
        assert answer.headers["X-Download-Disposition"] == attachment(name)
    return Door(answer.headers["X-Forgejo-Path"], answer.headers["X-Forgejo-Authorization"])


async def turned_away(client: httpx.AsyncClient, address: str) -> int:
    """The status a download is refused with, which the proxy hides."""
    answer = await client.get(address)
    assert not answer.is_success, address
    assert not {"X-Accel-Redirect", "X-Forgejo-Path", "X-Forgejo-Authorization"} & {*answer.headers}
    return answer.status_code


async def sent_in_parts(
    client: httpx.AsyncClient, fake: FakeAdapters, base: str, path: str, content: bytes
) -> str:
    """A file sent the way an organiser's browser sends one: started, each
    part to its signed address, finished and stored. Returns the upload's id.
    """
    started = await client.post(
        base,
        json={"path": path, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()},
        headers=ORIGIN,
    )
    assert started.status_code == 201, started.text
    transfer: dict[str, Any] = started.json()
    upload: str = transfer["id"]
    if transfer["status"] == "open":
        size = transfer["part_size"]
        numbers = list(range(1, -(-len(content) // size) + 1))
        signed = await client.post(
            f"{base}/{upload}/sign", json={"numbers": numbers}, headers=ORIGIN
        )
        assert signed.status_code == 200, signed.text
        for number, url in signed.json().items():
            start = (int(number) - 1) * size
            fake.objects.put(url, content[start : start + size])
        parts = (await client.get(f"{base}/{upload}")).json()["parts"]
        finished = await client.post(
            f"{base}/{upload}/finish",
            json={"parts": [{"number": part["number"], "etag": part["etag"]} for part in parts]},
            headers=ORIGIN,
        )
        assert finished.status_code == 200, finished.text
        await MACHINES[client].setup.settle()
    stored = await client.get(f"{base}/{upload}")
    assert stored.json()["status"] == "stored", stored.text
    return upload


async def prepared(
    client: httpx.AsyncClient, response: httpx.Response, task: str = TASK
) -> httpx.Response:
    """Wait for a fixture's preparation and return its exact publication answer."""
    if not response.is_success or response.json().get("status") != "preparing":
        return response
    await MACHINES[client].setup.settle()
    state = await client.get(f"{task}/preparation")
    assert state.status_code == 200, state.text
    assert state.json()["status"] == "ready", state.text
    return httpx.Response(
        response.status_code, json=state.json()["result"], request=response.request
    )

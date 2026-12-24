"""A save answers preparing and the polling route returns its publication."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from tests.http.integration.conftest import ORIGIN, TASK, read, starting
from unicon.domain.environment.tools import languages
from unicon.runtime import setup
from unicon.testing import FakeAdapters, Setup

CPP, PYTHON = (languages()[each].versions[0] for each in ("cpp", "python"))
ENVIRONMENT = {"cpp": {"version": CPP}, "python": {"packages": ["numpy"]}}


async def _save(client: httpx.AsyncClient) -> Any:
    before = await read(client, f"{TASK}/request")
    saved = await client.post(
        f"{TASK}/save",
        headers=ORIGIN,
        json={
            "request": {
                "request": {**before["request"], "environment": ENVIRONMENT},
                "token": before["token"],
            },
            "confirm": True,
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "preparing"
    return saved.json()


async def test_the_saved_environment_prepares_and_publishes_through_the_task_routes(
    client: httpx.AsyncClient, sum_task: FakeAdapters, held_setup: Setup
) -> None:
    saved = await _save(client)
    await held_setup.settle()
    ready = await client.get(f"{TASK}/preparation")
    assert ready.status_code == 200, ready.text
    assert ready.json()["id"] == saved["preparation"]
    assert ready.json()["status"] == "ready", ready.text
    assert ready.json()["result"]["number"] == 1
    data = await read(client, f"{TASK}/files/lock.json")
    assert "linux-aarch64" in data["content"] and "linux-64" in data["content"]

    state = (await client.get(TASK)).json()
    assert state["toolchains"] == {
        "cpp": {"name": "C++", "tool": f"gcc {CPP}", "version": CPP},
        "python": {"name": "Python", "tool": f"{PYTHON}.2", "version": None},
    }


async def test_a_package_that_cannot_be_prepared_is_named_at_its_place_in_the_task(
    client: httpx.AsyncClient, sum_task: FakeAdapters, held_setup: Setup
) -> None:
    sum_task.packages.refused = [
        {"path": ("environment", "python", "packages", 0), "message": "Move numpy."}
    ]
    await _save(client)
    await held_setup.settle()

    refused = await read(client, f"{TASK}/preparation")
    assert (refused["status"], refused["reason"]) == ("refused", "Move numpy.")
    assert refused["errors"] == [
        {"path": ["environment", "python", "packages", 0], "message": "Move numpy."}
    ]


async def test_a_task_whose_latest_save_prepared_nothing_has_no_preparation(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    assert await read(client, f"{TASK}/preparation") is None


async def test_a_preparation_the_last_process_left_is_interrupted_as_the_app_starts(
    app: FastAPI,
    client: httpx.AsyncClient,
    sum_task: FakeAdapters,
    held_setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    going = asyncio.Event()

    @asynccontextmanager
    async def slow(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        await going.wait()
        async with prepare(*args, **kwargs) as prepared:
            yield prepared

    prepare = sum_task.packages.prepare
    monkeypatch.setattr(sum_task.packages, "prepare", slow)
    await _save(client)

    async with starting(app, monkeypatch):
        left = await read(client, f"{TASK}/preparation")

    assert left["status"] == "refused"
    assert left["reason"] == "Preparing the packages was interrupted; save again"
    going.set()
    await held_setup.settle()


async def test_unicon_is_stopped_when_the_last_processs_preparations_cannot_be_interrupted(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped = []

    async def down() -> None:
        raise RuntimeError("the database did not answer")

    async def stop() -> None:
        stopped.append(True)

    monkeypatch.setattr(setup, "start", lambda **_: None)
    monkeypatch.setattr(setup, "stop", stop)
    monkeypatch.setattr("unicon.http.main.interrupt_preparations", down)

    with pytest.raises(RuntimeError, match="did not answer"):
        async with app.router.lifespan_context(app):
            pass

    assert stopped == [True]

"""Owner-bound multipart routes feed the existing task and workflow saves."""

import asyncio
import hashlib
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from tests.http.integration.conftest import ORIGIN, SUM, TASK, run_contest, sign_in_as, starting
from unicon.domain.roles import Role
from unicon.testing import FakeAdapters, Setup


async def _sent(client: httpx.AsyncClient, fake: FakeAdapters, base: str, body: bytes) -> str:
    started = await client.post(
        base,
        json={"path": "data.bin", "size": len(body), "sha256": hashlib.sha256(body).hexdigest()},
        headers=ORIGIN,
    )
    assert started.status_code == 201, started.text
    upload = started.json()["id"]
    assert isinstance(upload, str)
    signed = await client.post(f"{base}/{upload}/sign", json={"numbers": [1]}, headers=ORIGIN)
    assert signed.status_code == 200, signed.text
    fake.objects.put(signed.json()["1"], body)
    current = await client.get(f"{base}/{upload}")
    assert [part["number"] for part in current.json()["parts"]] == [1]
    assert [row["id"] for row in (await client.get(base)).json()] == [upload]
    part = current.json()["parts"][0]
    finished = await client.post(
        f"{base}/{upload}/finish",
        json={"parts": [{"number": part["number"], "etag": part["etag"]}]},
        headers=ORIGIN,
    )
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "finishing"
    return upload


async def test_task_parts_are_stored_before_the_existing_file_save_uses_them(
    client: httpx.AsyncClient, world: FakeAdapters, held_setup: Setup
) -> None:
    await run_contest(client, visibility="everyone")
    base = f"{TASK}/organise/part-uploads"
    upload = await _sent(client, world, base, b"task data")
    await held_setup.settle()
    assert (await client.get(f"{base}/{upload}")).json()["status"] == "stored"
    saved = await client.post(
        f"{TASK}/save",
        json={"changes": [{"path": "data.bin", "upload": upload, "token": None}], "confirm": True},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    tree = (await client.get(f"{TASK}/tree")).json()
    assert any(row["path"] == "data.bin" and row["upload"]["size"] == 9 for row in tree)
    assert world.objects.uploads == {}


async def test_a_copy_the_last_process_left_is_open_again_as_the_app_starts(
    app: FastAPI,
    client: httpx.AsyncClient,
    world: FakeAdapters,
    held_setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    going = asyncio.Event()
    store = world.uploads.store

    async def slow(*args: Any, **kwargs: Any) -> None:
        await going.wait()
        await store(*args, **kwargs)

    monkeypatch.setattr(world.uploads, "store", slow)
    base = f"{TASK}/organise/part-uploads"
    upload = await _sent(client, world, base, b"task data")

    async with starting(app, monkeypatch):
        listed = (await client.get(base)).json()

    assert [(row["id"], row["status"]) for row in listed] == [(upload, "open")]
    going.set()
    await held_setup.settle()


async def test_workflow_parts_are_stored_before_the_existing_draft_uses_them(
    client: httpx.AsyncClient, acme: FakeAdapters, held_setup: Setup
) -> None:
    await sign_in_as(client, acme, 8)
    assert (
        await client.post(
            "/api/v1/workflows", json={"owner": "bob", "name": "parts"}, headers=ORIGIN
        )
    ).status_code == 201
    workflow = "/api/v1/workflows/bob/parts"
    upload = await _sent(client, acme, workflow + "/part-uploads", b"workflow data")
    await held_setup.settle()
    assert (await client.get(f"{workflow}/part-uploads/{upload}")).json()["status"] == "stored"
    draft = (await client.get(workflow + "/draft")).json()
    saved = await client.put(
        workflow + "/draft",
        json={
            "request": draft["request"],
            "token": draft["token"],
            "changes": [{"path": "data.bin", "token": None, "upload": upload}],
        },
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    assert acme.objects.uploads == {}


@pytest.mark.parametrize("operation", ["read", "sign", "finish", "abort"])
async def test_another_owner_cannot_operate_a_task_transfer(
    client: httpx.AsyncClient, world: FakeAdapters, operation: str
) -> None:
    await run_contest(client)
    base = f"{TASK}/organise/part-uploads"
    started = await client.post(
        base, json={"path": "data.bin", "size": 1, "sha256": "f" * 64}, headers=ORIGIN
    )
    assert started.status_code == 201
    upload = started.json()["id"]
    assert isinstance(upload, str)
    await world.orgs.grant_role(20, SUM, Role.MANAGER)
    await sign_in_as(client, world, 20)
    if operation == "read":
        result = await client.get(f"{base}/{upload}")
    elif operation == "abort":
        result = await client.delete(f"{base}/{upload}", headers=ORIGIN)
    else:
        body = {"numbers": [1]} if operation == "sign" else {"parts": [{"number": 1, "etag": "x"}]}
        result = await client.post(f"{base}/{upload}/{operation}", json=body, headers=ORIGIN)
    assert result.status_code == 404
    assert result.json()["code"] == "not_found"

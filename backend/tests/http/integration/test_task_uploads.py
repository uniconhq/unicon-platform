"""An organiser's file into a task through the routes: sent in parts for
the path it is for, then a save naming the upload in place of content, which
writes the pointer to it, and the refusals such a save meets.
"""

import hashlib
import uuid
from typing import Any

import httpx

from tests.http.integration.conftest import (
    CONTEST,
    ORIGIN,
    SUM,
    TASK,
    read,
    run_contest,
    sent_in_parts,
    sign_in_as,
)
from unicon.domain.roles import Role
from unicon.testing import FakeAdapters

DATA = b"a dataset, pretend it is large\n" * 32
DIGEST = hashlib.sha256(DATA).hexdigest()
PATH = "data/weights.bin"
PARTS = f"{TASK}/organise/part-uploads"


async def _uploaded(
    client: httpx.AsyncClient, fake: FakeAdapters, path: str = PATH, content: bytes = DATA
) -> str:
    return await sent_in_parts(client, fake, PARTS, path, content)


async def _save(client: httpx.AsyncClient, *changes: dict[str, Any]) -> httpx.Response:
    return await client.post(f"{TASK}/save", json={"changes": list(changes)}, headers=ORIGIN)


async def test_an_organisers_upload_is_saved_into_the_task_and_read_as_an_upload(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    upload = await _uploaded(client, sum_task)

    saved = await _save(client, {"path": PATH, "upload": upload, "token": None})
    listed = await client.get(f"{TASK}/tree", params={"path": "data"})
    file = await read(client, f"{TASK}/files/{PATH}")
    typed = await read(client, f"{TASK}/files/task.yaml")
    top = await client.get(f"{TASK}/tree")

    assert saved.status_code == 200, saved.text
    assert [(entry["path"], entry["upload"]) for entry in listed.json()] == [
        (PATH, {"size": len(DATA), "digest": DIGEST})
    ]
    assert file["upload"] == {"size": len(DATA), "digest": DIGEST}
    assert DIGEST in file["content"]
    assert typed["upload"] is None
    assert all(entry["upload"] is None for entry in top.json())


async def test_an_upload_saved_again_replaces_the_one_before(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    first = await _uploaded(client, sum_task)
    await _save(client, {"path": PATH, "upload": first, "token": None})
    current = await read(client, f"{TASK}/files/{PATH}")
    again = await _uploaded(client, sum_task, content=DATA + b"one more row\n")

    written = await _save(client, {"path": PATH, "upload": again, "token": current["token"]})
    history = await client.get(f"{TASK}/history", params={"path": PATH})

    assert written.status_code == 200, written.text
    assert "number" in written.json() or "version" in written.json()
    assert len(history.json()) == 2
    assert (await read(client, f"{TASK}/files/{PATH}"))["upload"]["size"] == len(DATA) + 13


async def test_a_save_of_an_upload_while_the_contest_runs_asks_and_is_confirmed(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await run_contest(client)
    upload = await _uploaded(client, sum_task)
    body: dict[str, Any] = {"changes": [{"path": PATH, "upload": upload, "token": None}]}

    asked = await client.post(f"{TASK}/save", json=body, headers=ORIGIN)
    assert (asked.status_code, asked.json()["code"]) == (409, "confirmation_required")
    confirmed = {**body, "confirm": True, "asked": asked.json()["asked"]}
    written = await client.post(f"{TASK}/save", json=confirmed, headers=ORIGIN)

    assert (written.status_code, written.json()["number"]) == (200, 2), written.text


async def test_a_save_naming_an_upload_that_is_not_for_it_is_refused_at_its_path(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    upload = await _uploaded(client, sum_task)

    nobodys = await _save(client, {"path": PATH, "upload": str(uuid.uuid4()), "token": None})
    elsewhere = await _save(client, {"path": "data/other.bin", "upload": upload, "token": None})

    for refused in (nobodys, elsewhere):
        assert (refused.status_code, refused.json()["code"]) == (422, "invalid_inputs")
    assert [error["input"] for error in nobodys.json()["errors"]] == [PATH]
    assert [error["input"] for error in elsewhere.json()["errors"]] == ["data/other.bin"]
    assert (await client.get(f"{TASK}/tree", params={"path": "data"})).status_code == 404


async def test_an_upload_whose_bytes_are_not_stored_yet_is_refused(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    started = await client.post(
        PARTS, json={"path": PATH, "size": len(DATA), "sha256": DIGEST}, headers=ORIGIN
    )

    saved = await _save(client, {"path": PATH, "upload": started.json()["id"], "token": None})

    assert (saved.status_code, saved.json()["code"]) == (422, "invalid_inputs")
    assert [error["input"] for error in saved.json()["errors"]] == [PATH]


async def test_a_change_gives_content_or_an_upload_and_never_both(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    upload = str(uuid.uuid4())

    both = await _save(client, {"path": PATH, "content": "x", "upload": upload, "token": None})
    neither = await _save(client, {"path": PATH, "token": None})

    for refused in (both, neither):
        assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")


async def test_a_contests_file_takes_no_upload(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    upload = await _uploaded(client, sum_task)

    written = await client.put(
        f"{CONTEST}/files/data.bin", json={"upload": upload, "token": None}, headers=ORIGIN
    )
    both = await client.put(
        f"{CONTEST}/files/data.bin",
        json={"content": "x", "upload": upload, "token": None},
        headers=ORIGIN,
    )

    for refused in (written, both):
        assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")


async def test_an_upload_to_a_path_that_leaves_the_task_or_with_a_bad_digest_is_refused(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    leaves = await client.post(
        PARTS, json={"path": "../x.bin", "size": 1, "sha256": DIGEST}, headers=ORIGIN
    )
    bad = await client.post(
        PARTS, json={"path": PATH, "size": 1, "sha256": "not-a-digest"}, headers=ORIGIN
    )

    assert (leaves.status_code, leaves.json()["code"]) == (422, "invalid_path")
    assert (bad.status_code, bad.json()["code"]) == (422, "validation_error")


async def test_an_observer_starts_no_upload_and_saves_none(
    client: httpx.AsyncClient, world: FakeAdapters
) -> None:
    await world.orgs.grant_role(20, SUM, Role.OBSERVER)
    await sign_in_as(client, world, 20)

    refused = await client.post(
        PARTS, json={"path": PATH, "size": len(DATA), "sha256": DIGEST}, headers=ORIGIN
    )
    saved = await _save(client, {"path": PATH, "upload": str(uuid.uuid4()), "token": None})

    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert (saved.status_code, saved.json()["code"]) == (403, "forbidden")


async def test_an_organisers_upload_needs_a_session(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    client.cookies.clear()

    refused = await client.post(
        PARTS, json={"path": PATH, "size": len(DATA), "sha256": DIGEST}, headers=ORIGIN
    )

    assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")

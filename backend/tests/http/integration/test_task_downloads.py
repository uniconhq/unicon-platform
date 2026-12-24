"""A task's own files at the addresses its organisers download them by,
`/-/downloads/<org>/<contest>/<task>/versions/<version>/<path>`. Nobody without
a role reaching the task gets one.
"""

import re
from urllib.parse import quote

import httpx
import pytest

from tests.http.integration.conftest import (
    CONTEST,
    ORIGIN,
    SUM,
    TASK,
    opened,
    read,
    sent_in_parts,
    sign_in_as,
    turned_away,
)
from unicon.domain.errors import NotFound
from unicon.domain.roles import Role, Scope
from unicon.testing import FakeAdapters, Setup

DOWNLOADS = "/-/downloads/acme/spring/sum/versions"
DATA = b"a test's answer, pretend it is gigabytes\n" * 64
UPLOADED = "data/answer.bin"


async def _version(client: httpx.AsyncClient, path: str) -> str:
    """The version a read of the file names, as the page offering the
    download read it.
    """
    file = await read(client, f"{TASK}/files/{path}")
    version: str = file["version"]
    assert re.fullmatch(r"[0-9a-f]{40}", version), version
    return version


async def _write(client: httpx.AsyncClient, path: str, content: str) -> None:
    current = await client.get(f"{TASK}/files/{path}")
    token = current.json()["token"] if current.status_code == 200 else None
    written = await client.post(
        f"{TASK}/save",
        json={"changes": [{"path": path, "encoding": "utf-8", "content": content, "token": token}]},
        headers=ORIGIN,
    )
    assert written.status_code == 200, written.text


async def _upload(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    """DATA uploaded into the task at UPLOADED and saved, the way the
    organiser's browser does it.
    """
    upload = await sent_in_parts(client, fake, f"{TASK}/organise/part-uploads", UPLOADED, DATA)
    saved = await client.post(
        f"{TASK}/save",
        json={"changes": [{"path": UPLOADED, "upload": upload, "token": None}]},
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text


async def test_an_organiser_downloads_a_typed_file_and_an_upload_at_the_version_read(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await _upload(client, sum_task)
    typed = await read(client, f"{TASK}/files/task.yaml")
    typed_at = await _version(client, "task.yaml")
    uploaded_at = await _version(client, UPLOADED)

    door = await opened(client, f"{DOWNLOADS}/{typed_at}/task.yaml", "task.yaml")
    upload = await opened(client, f"{DOWNLOADS}/{uploaded_at}/data/answer.bin", "answer.bin")

    assert re.search(rf"/media/task\.yaml\?ref={typed_at}$", door.path), door.path
    assert await sum_task.content.fetch(door) == typed["content"].encode()
    # The upload's own bytes, not the pointer its commit holds.
    assert await sum_task.content.fetch(upload) == DATA


async def test_a_tasks_file_and_tree_entry_name_the_address_it_downloads_by_and_a_contests_none(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await _write(client, "data/a b.txt", "spaced\n")
    file = await read(client, f"{TASK}/files/data/a b.txt")
    entries = (await client.get(f"{TASK}/tree", params={"path": "data"})).json()
    top = (await client.get(f"{TASK}/tree")).json()
    contest = (await client.get(f"{CONTEST}/tree")).json()
    contest_file = await read(client, f"{CONTEST}/files/contest.yaml")

    assert file["href"] == f"{DOWNLOADS}/{file['version']}/data/a%20b.txt"
    [entry] = entries
    assert entry["href"] == file["href"]
    assert await sum_task.content.fetch(await opened(client, entry["href"])) == b"spaced\n"
    assert {each["href"] for each in top if each["kind"] == "directory"} == {None}
    assert {each["href"] for each in contest} == {None}
    assert contest_file["href"] is None


async def test_a_download_is_the_file_as_it_was_at_the_version_named(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await _write(client, "notes.txt", "first\n")
    first = await _version(client, "notes.txt")
    await _write(client, "notes.txt", "second\n")

    then = await opened(client, f"{DOWNLOADS}/{first}/notes.txt")
    at = await read(client, f"{TASK}/files/notes.txt?at={first}")

    assert at["version"] == first
    assert await sum_task.content.fetch(then) == b"first\n"


async def test_a_listed_file_downloads_at_the_version_the_listing_names(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    await _write(client, "data/big.txt", "listed\n")
    listing = await client.get(f"{TASK}/tree", params={"path": "data"})
    await _write(client, "data/big.txt", "saved since\n")

    (entry,) = listing.json()
    then = await opened(client, f"{DOWNLOADS}/{entry['version']}/data/big.txt")

    assert re.fullmatch(r"[0-9a-f]{40}", entry["version"]), entry
    assert await sum_task.content.fetch(then) == b"listed\n"


async def test_a_files_name_may_hold_spaces_and_accents(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    name = "my notes é.txt"
    await _write(client, f"data/{name}", "hello\n")
    version = await _version(client, f"data/{name}")

    door = await opened(client, f"{DOWNLOADS}/{version}/data/{quote(name)}", name)

    assert await sum_task.content.fetch(door) == b"hello\n"


@pytest.mark.parametrize(
    "scope",
    [SUM, Scope("acme", "spring"), Scope("acme")],
    ids=["the task", "its contest", "its org"],
)
async def test_an_observer_wherever_it_reaches_the_task_downloads_its_file(
    client: httpx.AsyncClient, world: FakeAdapters, scope: Scope
) -> None:
    version = await _version(client, "task.yaml")
    await world.orgs.grant_role(20, scope, Role.OBSERVER)
    await sign_in_as(client, world, 20)

    await opened(client, f"{DOWNLOADS}/{version}/task.yaml")


async def test_nobody_else_downloads_it_a_contestant_included(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    await sign_in_as(client, entered, 7)
    version = await _version(client, "task.yaml")
    address = f"{DOWNLOADS}/{version}/task.yaml"
    made = await client.post(f"{CONTEST}/tasks", json={"name": "other"}, headers=ORIGIN)
    assert made.status_code == 201, made.text
    entered.add_user(21, "dee")
    await entered.orgs.grant_role(21, Scope("acme", "spring", "other"), Role.ADMIN)

    await sign_in_as(client, entered, 20)
    contestant = await turned_away(client, address)
    await sign_in_as(client, entered, 21)
    elsewhere = await turned_away(client, address)
    entered.add_user(22, "eve")
    await sign_in_as(client, entered, 22)
    stranger = await turned_away(client, address)
    client.cookies.clear()
    nobody = await turned_away(client, address)

    assert [contestant, elsewhere, stranger, nobody] == [403, 403, 403, 401]
    assert entered.calls_to("media_door") == []


@pytest.mark.parametrize(
    "address",
    [
        "{at}/%2E%2E/task.yaml",
        "{at}/data//task.yaml",
        "{at}/task.yaml/",
        "{at}",
        "{at}/",
        "{at}/a%3Fb",
        "main/task.yaml",
        "HEAD/task.yaml",
        "0123abc/task.yaml",
        "{upper}/task.yaml",
        "/task.yaml",
    ],
    ids=[
        "up encoded",
        "an empty part",
        "a trailing slash",
        "no path",
        "an empty path",
        "a query in a name",
        "a branch",
        "head",
        "short",
        "upper case",
        "no version",
    ],
)
async def test_no_other_address_downloads_anything(
    client: httpx.AsyncClient, sum_task: FakeAdapters, address: str
) -> None:
    version = await _version(client, "task.yaml")

    at = f"{DOWNLOADS}/{address.format(at=version, upper=version.upper())}"

    assert await turned_away(client, at) in (404, 422)
    assert sum_task.calls_to("media_door") == []


async def test_a_file_or_a_version_the_task_lacks_is_forgejos_to_refuse(
    client: httpx.AsyncClient, sum_task: FakeAdapters
) -> None:
    # Nothing of the file is read to answer, so Forgejo refuses as it serves,
    # and the proxy turns that into its own 404.
    version = await _version(client, "task.yaml")

    missing = await opened(client, f"{DOWNLOADS}/{version}/nothing.txt")
    elsewhere = await opened(client, f"{DOWNLOADS}/{'f' * 40}/task.yaml")

    for door in (missing, elsewhere):
        with pytest.raises(NotFound):
            await sum_task.content.fetch(door)


@pytest.mark.parametrize(
    "address",
    [
        "/-/downloads/acme/spring/nothing/versions/{at}/task.yaml",
        "/-/downloads/acme/autumn/sum/versions/{at}/task.yaml",
        "/-/downloads/acme/spring/sum/version/{at}/task.yaml",
    ],
    ids=["a task not there", "a contest not there", "not the word"],
)
async def test_a_place_that_is_not_there_is_refused(
    client: httpx.AsyncClient, sum_task: FakeAdapters, address: str
) -> None:
    version = await _version(client, "task.yaml")

    assert await turned_away(client, address.format(at=version)) in (404, 422)

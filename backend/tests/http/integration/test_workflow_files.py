import hashlib

import httpx

from tests.http.integration.conftest import (
    BUILT_FILES,
    ORIGIN,
    opened,
    sent_in_parts,
    sign_in_as,
    turned_away,
)
from unicon.testing import CLASSIC_REQUEST, FakeAdapters


async def test_an_owner_uploads_saves_replaces_removes_and_versions_files(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    made = await client.post(
        "/api/v1/workflows", json={"owner": "bob", "name": "files"}, headers=ORIGIN
    )
    assert made.status_code == 201
    base = "/api/v1/workflows/bob/files"
    draft = (await client.get(f"{base}/draft")).json()
    classic = acme.state.repos[("unicon", "classic.workflow")].files
    acme.state.commit(
        acme.state.repos[("bob", "files.workflow")],
        {path: data for path, data in classic.items() if path not in BUILT_FILES},
        "Write workflow files",
        8,
    )
    content = b"print(42)\n"
    upload = await sent_in_parts(client, acme, f"{base}/part-uploads", "scorer/main.py", content)
    repo = acme.state.repos[("bob", "files.workflow")]
    saved = await client.put(
        f"{base}/draft",
        json={
            "request": CLASSIC_REQUEST,
            "token": draft["token"],
            "changes": [{"path": "scorer/main.py", "token": None, "upload": upload}],
        },
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    revision = saved.json()["revision"]
    tree = await client.get(f"{base}/tree", params={"path": "scorer"})
    assert tree.status_code == 200
    [file] = tree.json()
    assert (file["path"], file["unicon"]) == ("scorer/main.py", False)
    top = (await client.get(f"{base}/tree")).json()
    assert {entry["path"] for entry in top if entry["unicon"]} == {".forgejo", "values.yaml"}
    frozen = await client.post(
        f"{base}/versions",
        json={"version": "v1", "token": saved.json()["token"], "revision": revision},
        headers=ORIGIN,
    )
    assert frozen.status_code == 201, frozen.text
    replaced = await client.put(
        f"{base}/draft",
        json={
            "request": saved.json()["request"],
            "token": saved.json()["token"],
            "changes": [{"path": "scorer/main.py", "token": file["token"], "content": "print(43)"}],
        },
        headers=ORIGIN,
    )
    assert replaced.status_code == 200, replaced.text
    current = await client.get(f"{base}/files/scorer/main.py")
    assert current.status_code == 200
    assert current.json()["content"] == "print(43)"
    file = current.json()
    removed = await client.put(
        f"{base}/draft",
        json={
            "request": saved.json()["request"],
            "token": saved.json()["token"],
            "changes": [{"path": "scorer/main.py", "token": file["token"], "remove": True}],
        },
        headers=ORIGIN,
    )
    assert removed.status_code == 200, removed.text
    assert (await client.get(f"{base}/tree", params={"path": "scorer"})).json() == []
    assert (
        hashlib.sha256(content).hexdigest().encode()
        in acme.state.files_at(repo, repo.versions["v1"])["scorer/main.py"]
    )
    assert (
        await client.post(
            f"{base}/versions", json={"version": "v2", "revision": revision}, headers=ORIGIN
        )
    ).status_code == 409
    await sign_in_as(client, acme, 7)
    assert (await client.get(f"{base}/tree")).status_code == 403
    assert (await client.get(f"{base}/part-uploads/{upload}")).status_code == 403


async def test_whoever_reads_a_version_lists_and_downloads_the_files_it_was_frozen_with_by_href(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    made = await client.post(
        "/api/v1/workflows", json={"owner": "bob", "name": "shipped"}, headers=ORIGIN
    )
    assert made.status_code == 201
    base = "/api/v1/workflows/bob/shipped"
    draft = (await client.get(f"{base}/draft")).json()
    classic = acme.state.repos[("unicon", "classic.workflow")].files
    acme.state.commit(
        acme.state.repos[("bob", "shipped.workflow")],
        {path: data for path, data in classic.items() if path not in BUILT_FILES},
        "Write workflow files",
        8,
    )
    content = b"print(42)\n"
    upload = await sent_in_parts(client, acme, f"{base}/part-uploads", "scorer/main.py", content)
    saved = await client.put(
        f"{base}/draft",
        json={
            "request": CLASSIC_REQUEST,
            "token": draft["token"],
            "changes": [
                {"path": "scorer/main.py", "token": None, "upload": upload},
                {"path": "notes/read me.txt", "token": None, "content": "hello"},
            ],
        },
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text
    frozen = await client.post(
        f"{base}/versions",
        json={
            "version": "v1",
            "token": saved.json()["token"],
            "revision": saved.json()["revision"],
        },
        headers=ORIGIN,
    )
    assert frozen.status_code == 201, frozen.text
    later = await client.put(
        f"{base}/draft",
        json={
            "request": saved.json()["request"],
            "token": saved.json()["token"],
            "changes": [{"path": "notes/later.txt", "token": None, "content": "draft only"}],
        },
        headers=ORIGIN,
    )
    assert later.status_code == 200, later.text

    downloads = "/-/downloads/workflows/bob/shipped/versions"

    # What v1 was frozen with, not what the draft holds since.
    notes = await client.get(f"{base}/versions/v1/tree", params={"path": "notes"})
    assert notes.status_code == 200, notes.text
    assert [(entry["path"], entry["href"]) for entry in notes.json()] == [
        ("notes/read me.txt", "/-/downloads/workflows/bob/shipped/versions/v1/notes/read%20me.txt")
    ]
    [scorer] = (await client.get(f"{base}/versions/v1/tree", params={"path": "scorer"})).json()
    assert scorer["upload"]["size"] == len(content)
    given = await opened(client, f"{downloads}/v1/scorer/main.py", "main.py")
    assert await acme.workflows.fetch(given) == content
    spaced = await opened(client, f"{downloads}/v1/notes/read%20me.txt", "read me.txt")
    assert await acme.workflows.fetch(spaced) == b"hello"

    # Nothing but a version's own file, named as one.
    for refused in (
        "v2/scorer/main.py",
        "latest/scorer/main.py",
        "v1/..%2F..%2Fsecret",
        "v01/scorer/main.py",
    ):
        assert await turned_away(client, f"{downloads}/{refused}") in (403, 404, 422), refused

    await sign_in_as(client, acme, 7)
    assert [
        entry["path"]
        for entry in (await client.get(f"{base}/versions/v1/tree", params={"path": "notes"})).json()
    ] == ["notes/read me.txt"]
    await opened(client, f"{downloads}/v1/scorer/main.py")


async def test_whoever_may_change_a_workflow_downloads_its_drafts_files_at_the_address_named(
    client: httpx.AsyncClient, acme: FakeAdapters
) -> None:
    await sign_in_as(client, acme, 8)
    made = await client.post(
        "/api/v1/workflows", json={"owner": "bob", "name": "drafted"}, headers=ORIGIN
    )
    assert made.status_code == 201
    base = "/api/v1/workflows/bob/drafted"
    draft = (await client.get(f"{base}/draft")).json()
    saved = await client.put(
        f"{base}/draft",
        json={
            "request": draft["request"],
            "token": draft["token"],
            "changes": [{"path": "notes/read me.txt", "token": None, "content": "hello"}],
        },
        headers=ORIGIN,
    )
    assert saved.status_code == 200, saved.text

    downloads = "/-/downloads/workflows/bob/drafted/draft"
    href = f"{downloads}/notes/read%20me.txt"
    [listed] = (await client.get(f"{base}/tree", params={"path": "notes"})).json()
    assert listed["href"] == href
    assert (await client.get(f"{base}/files/notes/read me.txt")).json()["href"] == href
    assert await acme.workflows.fetch(await opened(client, href, "read me.txt")) == b"hello"
    for refused in ("..%2F..%2Fsecret", ""):
        assert await turned_away(client, f"{downloads}/{refused}") == 422, refused

    # Its draft is its writers', though anyone reads the workflow.
    await sign_in_as(client, acme, 7)
    assert await turned_away(client, href) == 403

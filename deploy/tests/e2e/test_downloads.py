"""Download one of a task's own files through the real proxy on the running
compose stack, as the organiser who made it, and not as anyone else.

The first row's input is past what the page saves inline (256 KiB), so the
file goes into Forgejo's large-file store through the upload door.
Through the proxy the download answers the bytes as uploaded, not the
pointer the repository holds.
"""

from __future__ import annotations

import base64
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from playwright.sync_api import APIResponse, Browser, Page, ViewportSize

from tests.e2e import api
from tests.e2e.stack import (
    APP,
    STATEMENT,
    approve,
    contest_settings,
    create,
    create_account,
    create_org,
    local,
    needs_stack,
    open_contest,
    register,
    reload_page,
    save_task,
    sign_in,
    submission_rate,
    upload_run_file,
    write_statement,
)

pytestmark = [needs_stack]

# Every byte value, after a line a test's input could hold: a file that is
# not text, which the download must carry unchanged, and long enough that
# the page sends it through the upload door rather than inline.
INPUT = b"2 1\r\n" + bytes(range(256)) * 1100
FILE = "input"
STORED = f"runs/1/input/{FILE}"
"""Where the save puts row 1's input: each run cell's file in a folder of its own."""
# What Forgejo's media endpoint answers with of its own that the door keeps
# from the browser: its cookie, and the names it gives the object and the
# headers its own pages' scripts read.
FORGEJOS_OWN = (
    "set-cookie",
    "access-control-expose-headers",
    "x-forgejo-object-type",
    "x-gitea-object-type",
)


def _read(page: Page, org: str, path: str) -> dict[str, Any]:
    read = page.request.get(
        f"{APP}/api/v1/orgs/{org}/contests/spring/tasks/sum/files/{path}"
    )
    assert read.status == 200, read.text()
    found: dict[str, Any] = read.json()
    assert isinstance(found["version"], str), found
    return found


def _address(org: str, version: str, path: str) -> str:
    """Where the organiser's page sends the browser for the file, each part
    encoded on its own (`taskDownloadHref` in the frontend)."""
    parts = [org, "spring", "sum", "versions", version, *path.split("/")]
    return f"{APP}/-/downloads/" + "/".join(quote(part, safe="") for part in parts)


def _download(page: Page, url: str) -> APIResponse:
    """`url` asked with the page's own cookies, as the browser asks it when
    the organiser follows the link, and nothing followed after it."""
    return page.request.get(url, max_redirects=0)


def _bytes_of(read: dict[str, Any]) -> bytes:
    if read["encoding"] == "base64":
        return base64.b64decode(read["content"])
    return str(read["content"]).encode()


def _headers(response: APIResponse, name: str) -> list[str]:
    return [h["value"] for h in response.headers_array if h["name"].lower() == name]


def _is_a_file(got: APIResponse, content: bytes, name: str) -> None:
    """`got` is `content`, to save as `name`, and says nothing of Forgejo's."""
    assert got.status == 200, got.text()
    assert got.body() == content
    assert _headers(got, "content-type") == ["application/octet-stream"]
    assert _headers(got, "content-disposition") == [f'attachment; filename="{name}"']
    assert _headers(got, "cache-control") == ["private, no-store"]
    assert _headers(got, "x-content-type-options") == ["nosniff"]
    assert _headers(got, "x-frame-options") == ["DENY"]
    assert _headers(got, "content-security-policy") == ["default-src 'none'; sandbox"]
    assert _headers(got, "referrer-policy") == ["same-origin"]
    for forgejos_own in FORGEJOS_OWN:
        assert _headers(got, forgejos_own) == [], forgejos_own


def test_an_organiser_downloads_a_tasks_file_and_a_contestant_does_not(
    browser: Browser,
) -> None:
    stamp = secrets.token_hex(3)
    organiser_name, contestant_name = f"e2e-o-{stamp}", f"e2e-c-{stamp}"
    org = f"e2e-org-{stamp}"
    organiser_password = create_account(organiser_name)
    contestant_password = create_account(contestant_name)

    viewport: ViewportSize = {"width": 1280, "height": 900}
    organiser = browser.new_context(viewport=viewport).new_page()
    contestant = browser.new_context(viewport=viewport).new_page()
    stranger = browser.new_context(viewport=viewport).new_page()
    for page in (organiser, contestant, stranger):
        page.set_default_timeout(30_000)

    sign_in(organiser, organiser_name, organiser_password)
    create_org(organiser, org)
    create(organiser, "spring", "Create contest", "New contest")
    workflow = api.publish_classic(api.Caller.of(organiser), org)
    create(organiser, "sum", "Create task", "New task", workflow)
    api.save_task(
        api.Caller.of(organiser),
        f"/orgs/{org}/contests/spring/tasks/sum",
        f"name: sum\nworkflow: {workflow}\n{api.SUM}",
        api.SUM_FILES,
    )
    reload_page(organiser)
    task_page = organiser.url
    submission_rate(organiser, 10, 60)
    upload_run_file(organiser, 1, "input", FILE, INPUT)
    save_task(organiser)

    stored = _read(organiser, org, STORED)
    assert stored["upload"] is not None, stored
    assert stored["upload"]["size"] == len(INPUT)
    url = _address(org, stored["version"], STORED)

    got = _download(organiser, url)

    _is_a_file(got, INPUT, "input")

    typed = _read(organiser, org, "task.yaml")
    assert typed["upload"] is None, typed
    got = _download(organiser, _address(org, typed["version"], "task.yaml"))
    _is_a_file(got, _bytes_of(typed), "task.yaml")

    write_statement(organiser, task_page, STATEMENT)
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    contest_settings(
        organiser,
        org,
        "spring",
        Name=f"Spring {stamp}",
        Start=local(now - timedelta(hours=1)),
        End=local(now + timedelta(hours=3)),
    )
    open_contest(organiser, org, "spring")
    sign_in(contestant, contestant_name, contestant_password)
    register(contestant, org, "spring")
    approve(organiser, org, "spring", contestant_name)

    for outsider in (contestant, stranger):
        refused = _download(outsider, url)
        assert refused.status == 404, refused.status
        assert INPUT not in refused.body()

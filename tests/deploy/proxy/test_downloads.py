"""Uploads and downloads: the backend decides, and then the bytes go
straight between the browser and Forgejo, with a credential the backend gives
and never the browser's own. A download is always a file to save, never a page
of this site, since contestants wrote it.

How the backend tells the proxy what to read is in `_found` and `_upload_to`
alone.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.deploy.proxy.conftest import SIGN_IN, Proxy
from tests.deploy.proxy.test_routes import SHA, SLOT

COMMIT = SHA[:40]
OWN = "/-/downloads/acme/spring/sum/3/files/a/b"

SUBMITTED = f"/api/v1/repos/k1/k2.sub/media/files/submission/main.py?ref={COMMIT}"
TASK_FILE = f"/api/v1/repos/k1/spring.sum.task/media/tests/a%20b.in?ref={COMMIT}"
WORKFLOW_FILE = f"/api/v1/repos/bob/tuned.workflow/media/scorer/main.py?ref={COMMIT}"
KINDS = {"submission": SUBMITTED, "task": TASK_FILE, "workflow": WORKFLOW_FILE}
"""Each kind of repository a download reads, and a file it may read there."""
CREDENTIAL = "token from-the-backend"


def _found(kind: str, file: str, **forgejo: Any) -> dict[str, Any]:
    """The backend letting a download through: `file` at Forgejo, in a
    repository of `kind`, answered as `forgejo` says."""
    allowed = [
        ("X-Accel-Redirect", "@download"),
        ("X-Forgejo-Kind", kind),
        ("X-Forgejo-Path", file),
        ("X-Forgejo-Authorization", CREDENTIAL),
        ("X-Download-Disposition", 'attachment; filename="main.py"'),
    ]
    return {"backend": {"headers": allowed}, "forgejo": forgejo}


def _upload_to(path: str, **forgejo: Any) -> dict[str, Any]:
    allowed = [
        ("X-Forgejo-Path", path),
        ("X-Forgejo-Authorization", "Basic from-the-backend"),
    ]
    return {"backend": {"status": 204, "headers": allowed}, "forgejo": forgejo}


@pytest.mark.parametrize(("kind", "file"), KINDS.items())
def test_a_download_reads_the_file_the_backend_names_and_only_of_its_kind(
    proxy: Proxy, kind: str, file: str
) -> None:
    got = proxy.ask("GET", OWN, answers=_found(kind, file, body="the bytes"))
    assert (got.status, got.body) == (200, b"the bytes")
    assert got.asked["forgejo"]["path"] == file

    for other in [*KINDS.keys() - {kind}, "", f"{kind} {kind}"]:
        got = proxy.ask("GET", OWN, answers=_found(other, file))
        assert got.asked["forgejo"]["path"] == "/-/no-such-download"


@pytest.mark.parametrize(("kind", "file"), KINDS.items())
@pytest.mark.parametrize(
    ("part", "instead"),
    [
        ("/media/", "/raw/"),
        (f"?ref={COMMIT}", "?ref=main"),
        (f"?ref={COMMIT}", f"?ref={COMMIT.upper()}"),
        (f"?ref={COMMIT}", f"?ref={COMMIT}&x=1"),
        (f"?ref={COMMIT}", ""),
        ("/media/", "/media/../media/"),
        ("/media/", "/media/./"),
        (f"?ref={COMMIT}", f"/%2e%2E/x?ref={COMMIT}"),
        (f"?ref={COMMIT}", f"%2fx?ref={COMMIT}"),
        (f"?ref={COMMIT}", f"%2Fx?ref={COMMIT}"),
        (f"?ref={COMMIT}", f"%5Cx?ref={COMMIT}"),
        # A repository whose name only starts with the kind's ending.
        ("/media/", "x/media/"),
        ("/repos/", "/repos/k3/"),
    ],
)
def test_nothing_but_a_file_at_a_commit_is_read_whatever_the_backend_says(
    proxy: Proxy, kind: str, file: str, part: str, instead: str
) -> None:
    got = proxy.ask("GET", OWN, answers=_found(kind, file.replace(part, instead)))

    assert got.asked["forgejo"]["path"] == "/-/no-such-download"


def test_a_submissions_own_document_is_not_read(proxy: Proxy) -> None:
    document = f"/api/v1/repos/k1/k2.sub/media/submission.json?ref={COMMIT}"
    got = proxy.ask("GET", OWN, answers=_found("submission", document))

    assert got.asked["forgejo"]["path"] == "/-/no-such-download"


@pytest.mark.parametrize(
    "address",
    [OWN, f"{OWN}?x=1", "/-/downloads/a/b/c/inputs/a%20b%25%3F%23%C3%A9//..x"],
)
def test_the_backend_is_asked_for_a_download_as_the_browser_asked_it(
    proxy: Proxy, address: str
) -> None:
    sent = {"Cookie": "unicon=alice"}
    asked = proxy.ask("GET", address, sent, answers=_found("task", TASK_FILE)).asked

    assert asked["backend"]["path"] == address
    assert asked["backend"]["headers"]["cookie"] == "unicon=alice"


@pytest.mark.parametrize(
    "asked",
    [
        f"HEAD {OWN}",
        f"PUT {OWN}",
        "GET /-/downloads",
        "GET /-/downloads/acme/spring/sum/3/files/a%2Fb",
        "GET /-/downloads/acme/spring%2fsum/3/files/a/b",
        f"GET {OWN}%0A",
        f"GET {OWN}%0a",
        "GET /@download",
    ],
)
def test_no_other_request_is_a_download(proxy: Proxy, asked: str) -> None:
    method, path = asked.split()
    got = proxy.ask(method, path, answers=_found("submission", SUBMITTED))

    assert got.status == 404
    assert got.asked == {}


def test_a_download_is_a_file_to_save_and_never_a_page_that_runs(proxy: Proxy) -> None:
    own = [
        ("Content-Type", "text/html"),
        ("Content-Disposition", "inline"),
        ("Cache-Control", "public"),
        ("X-Content-Type-Options", "none"),
        ("X-Frame-Options", "SAMEORIGIN"),
        ("Content-Security-Policy", "default-src *"),
        ("Referrer-Policy", "unsafe-url"),
        ("Set-Cookie", "session=forgejos"),
        ("Access-Control-Expose-Headers", "X-Forgejo-Object-Type"),
        ("X-Forgejo-Object-Type", "file"),
        ("X-Gitea-Object-Type", "file"),
        ("Etag", '"1"'),
    ]
    page = "<script>alert(1)</script>"
    answers = _found("submission", SUBMITTED, headers=own, body=page)
    got = proxy.ask("GET", OWN, answers=answers)

    assert (got.status, got.body) == (200, page.encode())
    headers = [
        (name.lower(), value)
        for name, value in got.headers.items()
        if name not in ("Server", "Date", "Connection")
    ]
    assert sorted(headers) == [
        ("cache-control", "private, no-store"),
        ("content-disposition", 'attachment; filename="main.py"'),
        ("content-length", str(len(page))),
        ("content-security-policy", "default-src 'none'; sandbox"),
        ("content-type", "application/octet-stream"),
        ("etag", '"1"'),
        ("referrer-policy", "same-origin"),
        ("x-content-type-options", "nosniff"),
        ("x-frame-options", "DENY"),
    ]


def test_forgejo_gets_the_backends_credential_and_nothing_else_of_the_browsers(
    proxy: Proxy,
) -> None:
    forged = {
        "Cookie": "unicon=alice",
        "Authorization": "token alices",
        # Forgejo would read the file as this person with an admin's credential.
        "Sudo": "bob",
        "X-Accel-Redirect": "/-/uploads/door",
        "X-Forgejo-Kind": "task",
        "X-Forgejo-Path": TASK_FILE,
        "X-Forgejo-Authorization": "token alices",
        "X-Download-Disposition": "inline",
        "X-Forwarded-For": "203.0.113.7",
    }
    answers = _found("submission", SUBMITTED)
    got = proxy.ask("GET", OWN, forged, body=b"sudo=bob", answers=answers)

    read = got.asked["forgejo"]
    assert (read["path"], read["length"]) == (SUBMITTED, 0)
    assert float(read["headers"].pop("x-arrived"))
    assert read["headers"].pop("x-real-ip") != "203.0.113.7"
    assert read["headers"].pop("x-forwarded-for") != "203.0.113.7"
    assert read["headers"] == {
        "host": SIGN_IN,
        "authorization": CREDENTIAL,
        "x-forwarded-proto": "http",
    }
    assert got.headers["Content-Disposition"] == 'attachment; filename="main.py"'


def test_a_dropped_download_resumes_where_it_stopped(proxy: Proxy) -> None:
    rest = [("Content-Range", "bytes 4-8/9"), ("Accept-Ranges", "bytes")]
    answers = _found("task", TASK_FILE, status=206, headers=rest, body="bytes")
    sent = {"Range": "bytes=4-", "If-Range": '"1"'}
    got = proxy.ask("GET", OWN, sent, answers=answers)

    assert (got.status, got.body) == (206, b"bytes")
    assert got.headers["Content-Range"] == "bytes 4-8/9"
    assert got.asked["forgejo"]["headers"]["range"] == "bytes=4-"
    assert got.asked["forgejo"]["headers"]["if-range"] == '"1"'


@pytest.mark.parametrize("server", ["backend", "forgejo"])
@pytest.mark.parametrize(
    "answer",
    [
        *({"status": status} for status in (302, 304, 307, 308)),
        *({"status": status} for status in (401, 403, 404, 422, 429, 500, 503)),
        {"fails": True},
    ],
    ids=str,
)
def test_a_refused_download_is_no_such_file_whoever_refuses_it(
    proxy: Proxy, server: str, answer: dict[str, Any]
) -> None:
    nowhere = proxy.ask("GET", "/nothing-here")
    why = [("Location", "http://garage:3900/signed"), ("Set-Cookie", "session=")]
    answers = _found("submission", SUBMITTED)
    answers[server] = {"body": "why", "headers": why, **answer}
    got = proxy.ask("GET", OWN, answers=answers)

    assert (got.status, got.body) == (404, nowhere.body)
    # nginx closes the connection after a server's error.
    unlike = {"Date": "", "Connection": ""}
    assert {**got.headers, **unlike} == {**nowhere.headers, **unlike}


def test_a_downloads_credential_reaches_neither_the_browser_nor_a_log(
    proxy: Proxy,
) -> None:
    unread = _found("submission", SUBMITTED)
    unread["backend"]["headers"] = unread["backend"]["headers"][1:]
    for answers in (
        _found("submission", SUBMITTED),
        _found("submission", SUBMITTED, fails=True),
        _found("submission", SUBMITTED, status=429),
        # With nothing that says to read a file.
        unread,
    ):
        got = proxy.ask("GET", OWN, answers=answers)
        assert "from-the-backend" not in str(got.headers)

    assert "from-the-backend" not in proxy.log("access") + proxy.log("error")


def test_a_download_arrives_as_forgejo_sends_it(proxy: Proxy) -> None:
    answers = _found("submission", SUBMITTED, streams=True)
    connection = proxy.connect("GET", OWN, answers=answers)

    assert connection.getresponse().readline() == b"data: first\n"
    connection.close()


STORED = f"/k1/k2.sub.git/info/lfs/objects/{SHA}/5"


def test_an_upload_goes_where_the_backend_says_without_the_browsers_sign_in(
    proxy: Proxy,
) -> None:
    sent = {"Cookie": "unicon=alice", "Authorization": "token alices"}
    own = [("Set-Cookie", "session=forgejos")]
    answers = _upload_to(STORED, headers=own)
    got = proxy.ask("PUT", f"/-/uploads/{SLOT}", sent, body=b"12345", answers=answers)

    assert got.status == 200
    assert "Set-Cookie" not in got.headers
    assert got.asked["backend"]["headers"]["cookie"] == "unicon=alice"
    assert got.asked["backend"]["headers"]["x-original-uri"] == f"/-/uploads/{SLOT}"
    assert got.asked["backend"]["length"] == 0
    stored = got.asked["forgejo"]
    assert (stored["path"], stored["length"]) == (STORED, 5)
    assert "cookie" not in stored["headers"]
    assert stored["headers"]["authorization"] == "Basic from-the-backend"
    assert stored["headers"]["host"] == SIGN_IN


@pytest.mark.parametrize(
    "path", ["", "/api/v1/user", f"/k1/../k2.git/info/lfs/objects/{SHA}/5"]
)
def test_an_upload_reaches_only_the_large_file_store_whatever_the_backend_says(
    proxy: Proxy, path: str
) -> None:
    got = proxy.ask("PUT", f"/-/uploads/{SLOT}", body=b"1", answers=_upload_to(path))

    assert got.asked["forgejo"]["path"] == "/-/no-such-upload"


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_an_upload_is_only_a_put(proxy: Proxy, method: str) -> None:
    got = proxy.ask(method, f"/-/uploads/{SLOT}", answers=_upload_to(STORED))

    assert got.status == 403
    assert got.asked == {}


def test_a_refused_upload_says_nothing_of_why(proxy: Proxy) -> None:
    refused = _upload_to(STORED, status=422, body="http://garage:3900")
    got = proxy.ask("PUT", f"/-/uploads/{SLOT}", body=b"1", answers=refused)

    assert got.status == 403
    assert b"garage" not in got.body

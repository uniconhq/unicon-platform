"""The API's JSON goes compressed to a browser that takes it so, and nothing
else does.
"""

from __future__ import annotations

import gzip
import json
from typing import Any

import pytest

from tests.deploy.proxy.conftest import Proxy
from tests.deploy.proxy.test_downloads import OWN, SUBMITTED, _found

TAKES_GZIP = {"Accept-Encoding": "gzip, deflate, br"}
ROWS = json.dumps([{"contestant": f"c{n}", "score": n} for n in range(150)])
JSON = "application/json"
MACHINES = "/api/v1/orgs/acme/machines"


def _answer(kind: str, body: str) -> dict[str, Any]:
    return {"backend": {"headers": [("Content-Type", kind)], "body": body}}


def test_a_leaderboard_is_compressed_for_a_browser_that_takes_it_so(
    proxy: Proxy,
) -> None:
    path, answers = "/api/v1/leaderboard", _answer(JSON, ROWS)
    small = proxy.ask("GET", path, TAKES_GZIP, answers=answers)
    whole = proxy.ask("GET", path, answers=answers)

    assert small.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(small.body) == whole.body == ROWS.encode()
    assert len(small.body) < len(whole.body) / 5
    assert whole.headers["Content-Encoding"] is None
    # Whoever keeps an answer keeps one for each kind of browser.
    assert small.headers["Vary"] == whole.headers["Vary"] == "Accept-Encoding"


@pytest.mark.parametrize(
    ("path", "answers"),
    [
        ("/api/v1/me", _answer(JSON, ROWS[:900])),
        ("/api/v1/public/image.svg", _answer("image/svg+xml", ROWS)),
        ("/api/v1/log", _answer("text/plain", ROWS)),
        ("/api/v1/live", _answer(JSON, ROWS)),
        # A machine's registration token, beside the name it was given.
        (MACHINES, _answer(JSON, ROWS)),
        (OWN, _found("submission", SUBMITTED, body=ROWS)),
    ],
)
def test_no_other_answer_is(proxy: Proxy, path: str, answers: dict[str, Any]) -> None:
    got = proxy.ask("GET", path, TAKES_GZIP, answers=answers)

    assert got.status == 200
    assert got.headers["Content-Encoding"] is None

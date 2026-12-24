"""How large a body each path takes, how many requests, and that a live stream is
passed on as it is written, up to a cap of streams from one address.
"""

from __future__ import annotations

import json
import runpy
import time
import uuid
from collections import Counter

import pytest

from tests.deploy.proxy.conftest import (
    APP,
    ARTIFACT_MAX,
    DEPLOY,
    SIGN_IN,
    STREAMS,
    STREAMS_PER_ADDRESS,
    Proxy,
)
from tests.deploy.proxy.test_downloads import STORED, _upload_to
from tests.deploy.proxy.test_routes import (
    ARTIFACTS,
    EXEC,
    OBJECT,
    PART,
    REPO,
    RUNNER,
    RUNNERS,
    RUNS,
    SLOT,
)

MIB = 1 << 20
LIVE = {"backend": {"streams": True}}


@pytest.mark.parametrize(
    ("host", "server", "asked", "most"),
    [
        (APP, "backend", "PUT /api/v1/orgs/acme", 16 * MIB),
        (APP, "garage", f"PUT {PART}", 17 * MIB),
        (SIGN_IN, "forgejo", "POST /user/settings/avatar", 8 * MIB),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/Declare", MIB),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/Declare/", MIB),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/Register", MIB),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/UpdateTask", MIB),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/UpdateStepSummary", MIB),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/UpdateLog", 8 * MIB),
        (SIGN_IN, "forgejo", f"POST {ARTIFACTS}/CreateArtifact", MIB),
        (SIGN_IN, "forgejo", f"POST {ARTIFACTS}/CreateArtifact/", MIB),
        (SIGN_IN, "forgejo", f"POST {ARTIFACTS}/FinalizeArtifact", MIB),
        (SIGN_IN, "forgejo", f"PUT {ARTIFACTS}/UploadArtifact?sig=1", ARTIFACT_MAX),
    ],
)
def test_a_body_is_taken_up_to_its_paths_limit(
    proxy: Proxy, host: str, server: str, asked: str, most: int
) -> None:
    method, path = asked.split()

    taken = proxy.ask(method, path, host=host, body=bytes(most))
    assert taken.status == 200
    assert taken.asked[server]["length"] == most

    refused = proxy.ask(method, path, host=host, claims=most + 1)
    assert refused.status == 413
    assert refused.asked == {}


def test_a_machine_with_a_16_tb_disk_can_declare_its_labels(proxy: Proxy) -> None:
    """It has one for each GB. The body is as the runner sends it, a protobuf
    list of strings."""
    setup = runpy.run_path(str(DEPLOY / "machine/setup.py"))
    spec = setup["Spec"](memory_mb=1 << 20, cores=128, disk_gb=16 << 10)
    labels = setup["label_names"](spec, "ours")
    body = b"".join(b"\x12%c%s" % (len(name), name.encode()) for name in labels)

    declared = proxy.ask("POST", f"{RUNNERS}/Declare", host=SIGN_IN, body=body)

    assert declared.status == 200
    assert declared.asked["forgejo"]["length"] == len(body)


@pytest.mark.parametrize("call", ["Declare", "Register", "FetchTask", "UpdateLog"])
@pytest.mark.parametrize(
    "header", ["Content-Encoding", "Connect-Content-Encoding", "Grpc-Encoding"]
)
def test_a_machine_sends_no_zipped_body(proxy: Proxy, call: str, header: str) -> None:
    """Forgejo unzips one whole, however large, before it checks the token."""
    refused = proxy.ask(
        "POST", f"{RUNNERS}/{call}", {header: "gzip"}, host=SIGN_IN, body=b"zipped"
    )

    assert refused.status == 415
    assert refused.asked == {}


@pytest.mark.parametrize(
    ("headers", "most", "size"),
    [
        ({"Content-Length": "10"}, 50, 10),
        ({"Content-Length": "100000"}, 4, 100_000),
        ({"Transfer-Encoding": "chunked"}, 4, 100_000),
    ],
)
def test_an_address_holds_only_so_many_runner_calls_and_fewer_large_ones(
    proxy: Proxy, headers: dict[str, str], most: int, size: int
) -> None:
    """Each one opened here never sends its body, so it stays open."""
    log = f"{RUNNERS}/UpdateLog"
    calls = [
        proxy.connect("POST", log, host=SIGN_IN, headers=headers)
        for _ in range(most - 1)
    ]
    time.sleep(0.2)
    assert proxy.ask("POST", log, host=SIGN_IN, body=bytes(size)).status == 200

    calls.append(proxy.connect("POST", log, host=SIGN_IN, headers=headers))
    time.sleep(0.2)
    refused = proxy.ask("POST", log, host=SIGN_IN, claims=size)
    small = proxy.ask("POST", RUNNER, host=SIGN_IN, body=b"small")
    for call in calls:
        call.close()

    assert refused.status == 429
    assert refused.asked == {}
    assert small.status == (429 if size == 10 else 200)


def test_a_contestants_file_may_be_2_gib_and_is_refused_before_it_is_sent(
    proxy: Proxy,
) -> None:
    path = f"/-/uploads/{SLOT}"
    no = {"backend": {"status": 403}}

    asked = proxy.ask("PUT", path, claims=2048 * MIB, answers=no)
    assert asked.status == 403
    assert asked.asked.keys() == {"backend"}
    assert asked.asked["backend"]["headers"]["x-upload-length"] == str(2048 * MIB)

    larger = proxy.ask("PUT", path, claims=2048 * MIB + 1, answers=no)
    assert larger.status == 413
    assert larger.asked == {}


def test_live_events_arrive_as_written_and_an_address_holds_only_so_many_streams(
    proxy: Proxy,
) -> None:
    streams = [
        proxy.connect("GET", "/api/v1/live", answers=LIVE)
        for _ in range(STREAMS_PER_ADDRESS)
    ]
    for stream in streams:
        assert stream.getresponse().readline() == b"data: first\n"

    assert proxy.ask("GET", "/api/v1/live").status == 503
    assert proxy.ask("GET", "/").status == 200
    for stream in streams:
        stream.close()


def test_the_whole_site_holds_only_so_many_streams(proxy: Proxy) -> None:
    """Each of these is alone at its own address, which leaves the proxy's
    connections past the cap for sign-in and pages."""
    asked = 2 * STREAMS
    live = "http://127.0.0.1/api/v1/live"
    answers = proxy.run(
        *("exec", "-T", "proxy", "sh", "-c"),
        f"for i in $(seq {asked}); do curl --silent --max-time 3 --output /dev/null"
        f" --interface 127.0.2.$i --header 'X-Answers: {json.dumps(LIVE)}'"
        f" --write-out '%{{http_code}}\\n' {live} & done; wait",
    )

    assert Counter(answers.split()) == {"200": STREAMS, "503": asked - STREAMS}
    assert proxy.ask("GET", "/").status == 200


@pytest.mark.parametrize(
    ("host", "server", "path"),
    [
        (APP, "forgejo", f"/-/uploads/{SLOT}"),
        (APP, "garage", PART),
        (SIGN_IN, "forgejo", f"{ARTIFACTS}/UploadArtifact?sig=1"),
    ],
)
def test_an_upload_is_passed_on_as_it_comes(
    proxy: Proxy, host: str, server: str, path: str
) -> None:
    """Held on the proxy's disk until its last byte, a crowd's uploads would
    fill it."""
    name = uuid.uuid4().hex
    upload = proxy.connect(
        "PUT",
        path,
        host=host,
        headers={"X-Ask": name},
        claims=MIB,
        answers=_upload_to(STORED),
    )
    upload.send(bytes(MIB // 2))

    deadline = time.monotonic() + 5
    while server not in proxy.asked_so_far(name) and time.monotonic() < deadline:
        time.sleep(0.05)
    asked = proxy.asked_so_far(name)
    upload.close()

    assert asked[server]["method"] == "PUT"


def test_the_backend_is_told_when_the_last_byte_of_a_request_came(
    proxy: Proxy,
) -> None:
    """Whatever the browser says of it."""

    def told(name: str) -> float:
        backend = proxy.asked_so_far(name)["backend"]
        return float(backend["headers"]["x-arrived"])

    late, between = uuid.uuid4().hex, uuid.uuid4().hex
    forged = {"X-Arrived": "1"}
    path = "/api/v1/orgs/acme/contests/spring/tasks/sum/submissions"
    submit = proxy.connect("POST", path, headers={"X-Ask": late, **forged}, claims=2)
    submit.send(b"{")
    proxy.ask("GET", "/api/v1/me", {"X-Ask": between, **forged})
    assert proxy.asked_so_far(late) == {}
    submit.send(b"}")
    assert submit.getresponse().status == 200
    submit.close()

    assert 1 < told(between) < told(late)


def test_form_posts_are_slowed_after_a_labs_worth(proxy: Proxy) -> None:
    answers = proxy.burst(400, "POST", "/user/login")

    assert 240 <= answers[200] < 260
    assert answers[200] + answers[429] == 400


@pytest.mark.parametrize(
    "asked",
    [
        f"POST {RUNNER}",
        f"POST {RUNNERS}/UpdateLog",
        f"POST {ARTIFACTS}/CreateArtifact",
        f"GET {REPO}/info/refs?service=git-upload-pack",
        f"POST {REPO}/git-upload-pack",
        f"POST {REPO}/info/lfs/objects/batch",
        f"GET {OBJECT}",
        "GET /v2/",
        "GET /v2/token",
        f"GET {EXEC}",
        f"GET {RUNS}",
    ],
)
def test_a_machine_may_send_more_than_the_forms_and_has_a_limit_of_its_own(
    proxy: Proxy, asked: str
) -> None:
    answers = proxy.burst(1000, *asked.split())

    assert answers[200] >= 500
    assert answers[429] > 0
    assert answers[200] + answers[429] == 1000

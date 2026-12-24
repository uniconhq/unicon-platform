"""What the proxy lets through, and to which server. Everything else answers
404 with nothing behind the proxy asked.
"""

from __future__ import annotations

from base64 import b64encode

import pytest

from tests.deploy.proxy.conftest import APP, DEPLOY, EXEC_IMAGE, SIGN_IN, Proxy

SHA = "0123456789abcdef" * 4
SLOT = "00000000-0000-4000-8000-000000000001"
REPO = "/unicon/x.git"
OBJECT = f"{REPO}/info/lfs/objects/{SHA}"
EXEC = f"/v2/unicon/primitive-exec/manifests/sha256:{SHA}"
RUNNERS = "/api/actions/runner.v1.RunnerService"
RUNNER = f"{RUNNERS}/FetchTask"
ARTIFACTS = "/twirp/github.actions.results.api.v1.ArtifactService"
PART = "/unicon-uploads/1?partNumber=1&uploadId=1&X-Amz-Signature=1"
RUNS = "/unicon-results/1/runs.json?X-Amz-Signature=1"


@pytest.mark.parametrize(
    ("host", "server", "asked"),
    [
        (APP, "frontend", "GET /"),
        (APP, "frontend", "GET /login"),
        (APP, "frontend", "GET /account"),
        (APP, "frontend", "GET /invites"),
        (APP, "frontend", "GET /orgs"),
        (APP, "frontend", "GET /orgs/acme/contests/spring/tasks/sum"),
        (APP, "frontend", "GET /workflows"),
        (APP, "frontend", "GET /workflows/acme/classic"),
        (APP, "frontend", "GET /contests/acme/spring"),
        (APP, "frontend", "GET /assets/index.js"),
        (APP, "frontend", "GET /favicon.svg"),
        (APP, "backend", "DELETE /api/v1/orgs/acme?force=true"),
        (APP, "backend", "GET /api/v1/auth/callback?code=1&state=1"),
        (APP, "backend", "GET /api/v1/files/a%2Fb..c/..d?from=/../x"),
        (APP, "backend", "GET /healthz"),
        (APP, "backend", "GET /readyz"),
        (APP, "garage", f"PUT {PART}"),
        (SIGN_IN, "forgejo", "GET /user/login"),
        (SIGN_IN, "forgejo", "POST /user/logout"),
        (SIGN_IN, "forgejo", "GET /user/sign_up"),
        (SIGN_IN, "forgejo", "GET /user/activate?code=1"),
        (SIGN_IN, "forgejo", "GET /user/forgot_password"),
        (SIGN_IN, "forgejo", "GET /user/recover_account?code=1"),
        (SIGN_IN, "forgejo", "GET /user/two_factor"),
        (SIGN_IN, "forgejo", "GET /user/webauthn"),
        (SIGN_IN, "forgejo", "GET /login/oauth/authorize?state=1"),
        (SIGN_IN, "forgejo", "POST /login/oauth/grant"),
        (SIGN_IN, "forgejo", "GET /user/settings"),
        (SIGN_IN, "forgejo", "GET /user/settings/account"),
        (SIGN_IN, "forgejo", "GET /user/settings/security"),
        (SIGN_IN, "forgejo", "POST /user/settings/avatar"),
        (SIGN_IN, "forgejo", "GET /user/settings/change_password"),
        (SIGN_IN, "forgejo", "GET /assets/css/unicon.css"),
        (SIGN_IN, "forgejo", "GET /avatars/1"),
        (SIGN_IN, "forgejo", f"POST {RUNNER}"),
        (SIGN_IN, "forgejo", f"POST {RUNNERS}/UpdateLog"),
        (SIGN_IN, "forgejo", f"PUT {ARTIFACTS}/UploadArtifact?sig=1"),
        (SIGN_IN, "forgejo", f"GET {REPO}/info/refs?service=git-upload-pack"),
        (SIGN_IN, "forgejo", f"POST {REPO}/git-upload-pack"),
        (SIGN_IN, "forgejo", f"POST {REPO}/info/lfs/objects/batch"),
        (SIGN_IN, "forgejo", f"GET {OBJECT}"),
        (SIGN_IN, "forgejo", "GET /v2/"),
        (SIGN_IN, "forgejo", "GET /v2/token"),
        (SIGN_IN, "forgejo", f"HEAD {EXEC}"),
        (SIGN_IN, "garage", f"GET {RUNS}"),
    ],
)
def test_a_listed_path_reaches_its_server_as_it_was_asked(
    proxy: Proxy, host: str, server: str, asked: str
) -> None:
    method, path = asked.split()
    got = proxy.ask(method, path, host=host)

    assert got.status == 200
    assert {name: f"{it['method']} {it['path']}" for name, it in got.asked.items()} == {
        server: asked
    }


@pytest.mark.parametrize(
    ("host", "asked"),
    [
        (APP, "GET /some/unlisted/path"),
        (APP, "GET /.env"),
        (APP, "GET /index.html"),
        (APP, "GET /orgsx"),
        (APP, "GET /workflowsx"),
        (APP, "GET /contests"),
        (APP, "GET /user/login"),
        (APP, "GET /openapi.json"),
        (APP, "POST /api/v1/events/forgejo"),
        (APP, "GET /-/uploads/door"),
        (APP, "PUT /-/uploads/door"),
        (APP, "PUT /-/uploads/not-a-slot"),
        (APP, f"PUT /-/uploads/{SLOT}/extra"),
        (APP, f"GET {PART}"),
        (APP, "PUT /unicon-uploads/1?partNumber=1&uploadId=1"),
        (APP, "PUT /unicon-uploads/1?partNumber=0&uploadId=1&X-Amz-Signature=1"),
        (APP, "PUT /unicon-uploads/1?partNumber=1&X-Amz-Signature=1"),
        (APP, f"GET {RUNS}"),
        (APP, "GET /-/downloads/a/b/c/3/x/../../../../../../../api/z"),
        (APP, "GET /-/downloads/a/b/c/3/%2e%2E/%2e./.%2e/../../../api/z"),
        (APP, "GET /-/downloads/a/b/c/3/x%2f..%2F..%2f..%2F..%2F..%2F..%2F..%2Fapi/z"),
        (APP, "GET /orgs/./acme"),
        (APP, "GET /api/v1/.."),
        (SIGN_IN, "GET /explore"),
        (SIGN_IN, "GET /unicon"),
        (SIGN_IN, "GET /unicon/x"),
        (SIGN_IN, "GET /api/v1/version"),
        (SIGN_IN, "GET /api/swagger"),
        (SIGN_IN, "POST /login/oauth/access_token"),
        (SIGN_IN, "GET /user/settings/applications"),
        (SIGN_IN, "GET /user/settings/keys"),
        (SIGN_IN, "POST /user/settings/account/delete"),
        (SIGN_IN, f"GET {RUNNER}"),
        (SIGN_IN, f"GET {RUNNERS}/UpdateLog"),
        (SIGN_IN, f"GET {REPO}/info/refs"),
        (SIGN_IN, f"GET {REPO}/info/refs?service=git-receive-pack"),
        (SIGN_IN, f"POST {REPO}/info/refs?service=git-upload-pack"),
        (SIGN_IN, f"GET {REPO}/git-upload-pack"),
        (SIGN_IN, f"POST {REPO}/git-receive-pack"),
        (SIGN_IN, f"GET {REPO}/info/lfs/objects/batch"),
        (SIGN_IN, f"PUT {OBJECT}"),
        (SIGN_IN, f"PUT {OBJECT}/12"),
        (SIGN_IN, f"POST {REPO}/info/lfs/verify"),
        (SIGN_IN, f"POST {REPO}/info/lfs/locks"),
        (SIGN_IN, f"PUT {EXEC}"),
        (SIGN_IN, "POST /v2/"),
        (SIGN_IN, "POST /v2/token"),
        (SIGN_IN, "GET /v2/unicon/primitive-exec/manifests/latest"),
        (SIGN_IN, f"GET /v2/unicon/other/manifests/sha256:{SHA}"),
        (SIGN_IN, f"PUT {RUNS}"),
        (SIGN_IN, "GET /unicon-results/1/runs.json"),
        (SIGN_IN, "GET /unicon-results/?X-Amz-Signature=1"),
        (SIGN_IN, "GET /unicon/%2E%2E/user/login"),
        (SIGN_IN, "GET /assets/../api/v1/version"),
        (SIGN_IN, "GET /assets/x%2F..%2Fy"),
        (SIGN_IN, "GET /assets/x%5Cy"),
    ],
)
def test_every_other_path_or_method_reaches_nothing(
    proxy: Proxy, host: str, asked: str
) -> None:
    method, path = asked.split()
    got = proxy.ask(method, path, host=host)

    assert got.status == 404
    assert got.asked == {}


@pytest.mark.parametrize(
    "asked",
    [
        f"GET {REPO}/info/refs?service=git-upload-pack",
        f"POST {REPO}/git-upload-pack",
        f"POST {REPO}/info/lfs/objects/batch",
        f"GET {OBJECT}",
        "GET /v2/",
        "GET /v2/token",
        f"GET {EXEC}",
    ],
)
@pytest.mark.parametrize(("name", "status"), [("alice", 404), ("x-access-token", 200)])
def test_a_repository_takes_a_jobs_token_and_never_a_persons_password(
    proxy: Proxy, asked: str, name: str, status: int
) -> None:
    method, path = asked.split()
    basic = "Basic " + b64encode(f"{name}:guess".encode()).decode()
    got = proxy.ask(method, path, {"Authorization": basic}, host=SIGN_IN)

    assert got.status == status
    reached = {name: it["headers"]["authorization"] for name, it in got.asked.items()}
    assert reached == ({"forgejo": basic} if status == 200 else {})


@pytest.mark.parametrize(
    "asked",
    [
        f"GET {REPO}/info/refs?service=git-upload-pack",
        f"POST {REPO}/git-upload-pack",
        f"POST {REPO}/info/lfs/objects/batch",
        f"GET {OBJECT}",
    ],
)
def test_a_repository_is_never_read_with_a_browsers_sign_in(
    proxy: Proxy, asked: str
) -> None:
    method, path = asked.split()
    got = proxy.ask(method, path, {"Cookie": "session=alice"}, host=SIGN_IN)

    assert "cookie" not in got.asked["forgejo"]["headers"]
    assert got.asked["forgejo"]["headers"]["host"] == SIGN_IN


@pytest.mark.parametrize(
    ("host", "server", "asked"),
    [
        (APP, "backend", "GET /api/v1/me"),
        (SIGN_IN, "forgejo", "GET /user/login"),
        (SIGN_IN, "forgejo", f"GET {REPO}/info/refs?service=git-upload-pack"),
        (SIGN_IN, "forgejo", f"POST {REPO}/git-upload-pack"),
        (SIGN_IN, "forgejo", f"POST {REPO}/info/lfs/objects/batch"),
        (SIGN_IN, "forgejo", f"GET {OBJECT}"),
    ],
)
def test_a_server_is_told_the_connections_address_not_the_one_a_client_writes(
    proxy: Proxy, host: str, server: str, asked: str
) -> None:
    method, path = asked.split()
    forged = {name: "203.0.113.7" for name in ("X-Forwarded-For", "X-Real-IP")}
    told = proxy.ask(method, path, forged, host=host).asked[server]["headers"]

    assert told["x-real-ip"] == told["x-forwarded-for"] != "203.0.113.7"
    assert told["x-forwarded-proto"] == "http"


def test_a_grading_machine_downloads_this_repositorys_setup_script(
    proxy: Proxy,
) -> None:
    got = proxy.ask("GET", "/machines/setup.py")

    assert got.body == (DEPLOY / "machine" / "setup.py").read_bytes()


# The last three are answered by nginx with a header of their own.
@pytest.mark.parametrize(
    ("host", "path"),
    [
        (APP, "/"),
        (APP, "/nothing-here"),
        (SIGN_IN, "/user/login"),
        (APP, "/machines/setup.py"),
        (SIGN_IN, "/"),
        (SIGN_IN, "/-/sign-out"),
    ],
)
def test_every_page_is_kept_out_of_frames_and_sends_its_address_nowhere_else(
    proxy: Proxy, host: str, path: str
) -> None:
    own = [("X-Frame-Options", "ALLOWALL"), ("Content-Security-Policy", "a b")]
    got = proxy.ask("GET", path, host=host, answers={"forgejo": {"headers": own}})

    assert got.headers.get_all("X-Content-Type-Options") == ["nosniff"]
    assert got.headers.get_all("X-Frame-Options") == ["DENY"]
    assert got.headers.get_all("Content-Security-Policy") == ["frame-ancestors 'none'"]
    assert got.headers.get_all("Referrer-Policy") == ["same-origin"]


def test_a_grading_machine_reads_which_exec_grades(proxy: Proxy) -> None:
    answer = proxy.ask("GET", "/-/exec-image", host=SIGN_IN)
    assert (answer.status, answer.body) == (200, f"{EXEC_IMAGE}\n".encode())
    assert answer.asked == {}


def test_signing_out_clears_forgejos_cookies_and_leads_back_to_the_app(
    proxy: Proxy,
) -> None:
    answer = proxy.ask("GET", "/-/sign-out", host=SIGN_IN)

    assert (answer.status, answer.headers["Location"]) == (302, f"http://{APP}/")
    cleared = answer.headers.get_all("Set-Cookie") or []
    assert {cookie.split("; ")[0] for cookie in cleared} == {"session=", "persistent="}
    assert all("Max-Age=0" in cookie for cookie in cleared)

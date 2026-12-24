"""The proxy's logs hold no credential that a request's address carries: a
sign-in's `code` and `state`, the code in a mailed link, an S3 or artifact
link's signature. It reaches them in the request's own address, and in the
Referer of all that a page with such an address loads or posts.
"""

from __future__ import annotations

import secrets

import pytest

from tests.deploy.proxy.conftest import APP, SIGN_IN, Proxy

FAIL = {name: {"fails": True} for name in ("backend", "forgejo", "garage", "frontend")}
"""nginx's error log names a request, address and Referer whole, when the
server behind it fails."""


def _logged(proxy: Proxy, host: str, method: str, path: str, referer: str) -> str:
    """Both logs' lines on a request to `path`, answered and then failed."""
    ours = f"asked-{secrets.token_hex(8)}"
    sent = {"Referer": referer, "User-Agent": ours}
    assert proxy.ask(method, path, sent, host=host).status == 200
    assert proxy.ask(method, path, sent, host=host, answers=FAIL).status == 502
    access = [line for line in proxy.log("access").splitlines() if ours in line]
    assert len(access) == 2
    return "\n".join([*access, proxy.log("error")])


@pytest.mark.parametrize(
    ("host", "method", "path"),
    [
        (APP, "GET", "/api/v1/auth/callback?code={0}&state={0}"),
        (APP, "PUT", "/unicon-uploads/1?partNumber=1&uploadId=1&X-Amz-Signature={0}"),
        (SIGN_IN, "GET", "/unicon-results/1/runs.json?X-Amz-Signature={0}"),
        (SIGN_IN, "GET", "/login/oauth/authorize?state={0}"),
        (SIGN_IN, "GET", "/user/activate?code={0}"),
        (SIGN_IN, "GET", "/user/recover_account?code={0}"),
        (
            SIGN_IN,
            "PUT",
            "/twirp/github.actions.results.api.v1.ArtifactService/Upload?sig={0}",
        ),
    ],
)
def test_a_credential_in_an_address_reaches_no_log(
    proxy: Proxy, host: str, method: str, path: str
) -> None:
    secret = secrets.token_hex(16)
    logged = _logged(proxy, host, method, path.format(secret), "")

    assert f'"{method} {path.partition("?")[0]}"' in logged
    assert secret not in logged


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/assets/js/index.js"),
        ("GET", "/avatars/1"),
        ("GET", "/avatar/1"),
        ("GET", "/user/avatar/alice/1"),
        ("GET", "/favicon.ico"),
        ("GET", "/manifest.json"),
        ("GET", "/user/login"),
        ("GET", "/user/sign_up"),
        ("GET", "/user/forgot_password"),
        ("GET", "/user/settings"),
        ("POST", "/user/logout"),
        ("POST", "/user/two_factor"),
        ("POST", "/user/webauthn/assertion"),
        ("POST", "/user/recover_account"),
        ("POST", "/login/oauth/grant"),
    ],
)
def test_a_credential_in_a_pages_address_reaches_no_log_through_its_referer(
    proxy: Proxy, method: str, path: str
) -> None:
    secret = secrets.token_hex(16)
    page = f"http://{SIGN_IN}/user/recover_account"
    logged = _logged(proxy, SIGN_IN, method, path, f"{page}?code={secret}")

    assert f'"{page}"' in logged
    assert secret not in logged


def test_a_failed_request_to_the_rest_of_the_api_is_logged_whole(proxy: Proxy) -> None:
    query = secrets.token_hex(16)

    proxy.ask("GET", f"/api/v1/orgs?page={query}", answers=FAIL)

    assert f"/api/v1/orgs?page={query}" in proxy.log("access")
    assert f"/api/v1/orgs?page={query}" in proxy.log("error")


@pytest.mark.parametrize(
    "path",
    [
        "/twirp/github.actions.results.api.v1.ArtifactService/Upload?sig={0}",
        "/unicon-results/1/runs.json?X-Amz-Signature={0}",
    ],
)
def test_a_credential_in_a_refused_burst_reaches_no_log(
    proxy: Proxy, path: str
) -> None:
    secret = secrets.token_hex(16)

    assert proxy.burst(1000, "GET", path.format(secret))[429] > 0

    assert secret not in proxy.log("access") + proxy.log("error")


def test_the_access_log_says_which_server_failed(proxy: Proxy) -> None:
    ours = f"asked-{secrets.token_hex(8)}"

    proxy.ask("GET", "/user/login", {"User-Agent": ours}, host=SIGN_IN, answers=FAIL)

    [line] = [line for line in proxy.log("access").splitlines() if ours in line]
    assert line.endswith(':3000" "502"')

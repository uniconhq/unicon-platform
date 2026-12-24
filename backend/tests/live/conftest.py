"""What the live tests share: the running Forgejo they are pointed at, the
platform account's own client, a `ForgejoGitHost` over it, and the people a
test makes and removes. Every name a test makes carries a random suffix.
"""

import os
import secrets
import subprocess
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from unicon.adapters import JoinedAdapters
from unicon.adapters.ci.fake import FakeCi
from unicon.adapters.fake_world import FakeWorld
from unicon.adapters.git_host.forgejo import ForgejoGitHost
from unicon.adapters.mail.smtp import NoMail
from unicon.adapters.objects.fake import FakeObjects
from unicon.domain.ci_files.task_file import TaskFacts, build_task
from unicon.domain.identity import AsUser, Credential
from unicon.domain.keys import key_from_name
from unicon.runtime.setup import Setup
from unicon.settings import ForgejoSettings
from unicon.testing import APP_URL, CALLBACK_PATH, classic_task, settings_for_tests

URL = os.environ.get("UNICON_LIVE_FORGEJO_URL")
ADMIN_TOKEN = os.environ.get("UNICON_LIVE_FORGEJO_ADMIN_TOKEN")
FORGEJO_PUBLIC_URL = os.environ.get("UNICON_LIVE_FORGEJO_PUBLIC_URL")
PASSWORD = "live-password-123"

LIVE = [
    pytest.mark.live,
    pytest.mark.skipif(not URL or not ADMIN_TOKEN, reason="no live Forgejo configured"),
]


@pytest.fixture(scope="module")
def stamp() -> str:
    return secrets.token_hex(3)


@pytest.fixture(scope="module")
def admin() -> httpx.Client:
    assert URL and ADMIN_TOKEN
    return httpx.Client(
        base_url=URL.rstrip("/"), headers={"Authorization": f"token {ADMIN_TOKEN}"}, timeout=30
    )


def live_git_host(admin: httpx.Client) -> ForgejoGitHost:
    assert URL and ADMIN_TOKEN
    return ForgejoGitHost(
        ForgejoSettings(
            internal_url=URL,
            admin_token=ADMIN_TOKEN,
            platform_account=platform_account(admin),
            oauth_client_id="unused",
            oauth_client_secret="unused",
            registration_open=True,
        ),
        public_url=FORGEJO_PUBLIC_URL or URL,
        sign_in_redirect_uri="http://unused/callback",
    )


def platform_account(admin: httpx.Client) -> str:
    return str(admin.get("/api/v1/user").json()["login"])


@pytest.fixture
async def live_setup(migrated_database_url: str, admin: httpx.Client) -> AsyncIterator[Setup]:
    """A setup over the live Forgejo, the fake CI and the test Postgres, with
    the platform reached at the backend's name inside the deployment.
    """
    settings = settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_PUBLIC_URL,
    )
    built = Setup.build(
        settings,
        callback_path=CALLBACK_PATH,
        adapters=live_adapters(admin),
        keys=key_from_name,
    )
    try:
        yield built
    finally:
        await built.stop()


def live_adapters(admin: httpx.Client) -> JoinedAdapters:
    """The live Forgejo joined with the fake CI and the fake object store, as
    the runtime joins its parts, with no mail server."""
    world = FakeWorld()
    return JoinedAdapters(
        git=live_git_host(admin),
        ci=FakeCi(world),
        objects=FakeObjects(world.clock),
        mail=NoMail(),
    )


@pytest.fixture
async def git_host(admin: httpx.Client) -> AsyncIterator[ForgejoGitHost]:
    built = live_git_host(admin)
    try:
        yield built
    finally:
        await built.aclose()


def starter_files(title: str) -> dict[str, bytes]:
    """A starter task's files, Unicon's built from its request as a draft."""
    request, files = classic_task(title)
    built = build_task(request, TaskFacts())
    return {**files, **{path: content for path, content in built.items() if content is not None}}


def git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """`git` with no stored credentials and no prompt for one."""
    return subprocess.run(
        ["git", "-c", "credential.helper=", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        check=False,
    )


def make_user(admin: httpx.Client, username: str) -> dict[str, Any]:
    """A person at Forgejo with the shared test password."""
    created = admin.post(
        "/api/v1/admin/users",
        json={
            "username": username,
            "email": f"{username}@unicon.invalid",
            "password": PASSWORD,
            "must_change_password": False,
        },
    )
    assert created.status_code == 201, created.text
    person: dict[str, Any] = created.json()
    return person


def delete_user(admin: httpx.Client, username: str) -> None:
    admin.delete(f"/api/v1/admin/users/{username}", params={"purge": "true"})


def credential_of(admin: httpx.Client, username: str) -> Credential:
    """A personal token standing in for the credential a sign-in yields:
    Forgejo takes either as a bearer.
    """
    minted = httpx.post(
        f"{admin.base_url}/api/v1/users/{username}/tokens",
        auth=(username, PASSWORD),
        json={"name": f"live-{secrets.token_hex(3)}", "scopes": ["all"]},
        timeout=30,
    )
    assert minted.status_code == 201, minted.text
    return Credential(
        access=str(minted.json()["sha1"]),
        refresh="",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def as_person(admin: httpx.Client, person: dict[str, Any]) -> AsUser:
    return AsUser(int(person["id"]), credential_of(admin, str(person["login"])))


def delete_org(admin: httpx.Client, org: str) -> None:
    """The org and every repository in it, when there is one."""
    found = admin.get(f"/api/v1/orgs/{org}/repos", params={"limit": 50})
    for repo in found.json() if found.status_code == 200 else []:
        admin.delete(f"/api/v1/repos/{org}/{repo['name']}")
    admin.delete(f"/api/v1/orgs/{org}")

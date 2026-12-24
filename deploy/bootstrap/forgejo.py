"""Forgejo: the service account, the admin token and the OAuth apps, driven
from inside the Forgejo container with the curl the image ships, since its API
is reachable on the compose network and nowhere else.

Nothing secret goes on a command line: curl reads its whole configuration from
standard input. The one exception the Forgejo binary forces is its `admin user`
commands, which take the password only as an argument.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any

from bootstrap.compose import Compose

PROVISIONING_TOKEN_NAME = "unicon-provisioning"
# The Forgejo binary refuses to run as root, and compose exec is root by default.
CONTAINER_USER = "git"
API_INSIDE_THE_CONTAINER = "http://localhost:3000/api/v1"
GIT_INSIDE_THE_CONTAINER = "http://localhost:3000"
# Clones $1 and pushes commit $2 to $3's main, forced. The header with the
# credential comes on standard input and goes into git's environment.
PUSH_COMMIT = """set -eu
IFS= read -r header
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git clone --quiet --bare "$1" "$work"
GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="$header" \\
  git -C "$work" push --quiet --force "$3" "$2:refs/heads/main"
"""


class ForgejoError(Exception):
    """Forgejo refused something bootstrap needs."""


@dataclass(frozen=True)
class OAuthApplication:
    client_id: str
    client_secret: str


class Forgejo:
    def __init__(self, compose: Compose, service: str) -> None:
        self._compose = compose
        self._service = service

    def ensure_user(
        self, username: str, password: str, email: str, admin: bool
    ) -> bool:
        """Returns True if this run created the account.

        An account that already exists has its password set again: the Forgejo
        volume can outlive the .env.generated that was generated with it, and
        Forgejo cannot read a password back.
        """
        if self._user_exists(username):
            self._compose.execute(
                self._service,
                "forgejo",
                "admin",
                "user",
                "change-password",
                "--username",
                username,
                "--password",
                password,
                "--must-change-password=false",
                user=CONTAINER_USER,
            )
            return False
        arguments = [
            "forgejo",
            "admin",
            "user",
            "create",
            "--username",
            username,
            "--password",
            password,
            "--email",
            email,
            "--must-change-password=false",
        ]
        if admin:
            arguments.append("--admin")
        self._compose.execute(self._service, *arguments, user=CONTAINER_USER)
        return True

    def _user_exists(self, username: str) -> bool:
        """Splitting on whitespace is safe because no column before the name
        can hold a space."""
        listing = self._compose.execute(
            self._service, "forgejo", "admin", "user", "list", user=CONTAINER_USER
        )
        for line in listing.splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 2 and fields[1] == username:
                return True
        return False

    def token_is_valid(self, token: str) -> bool:
        if not token:
            return False
        status, _ = self.api("GET", "/user", token=token)
        return status == 200

    def mint_access_token(self, username: str, password: str) -> str:
        """Replace the admin token: Forgejo shows a token once, so a lost one
        cannot be recovered."""
        auth = (username, password)
        for token in _ok(self.api("GET", f"/users/{username}/tokens", auth=auth)):
            if token["name"] == PROVISIONING_TOKEN_NAME:
                _ok(
                    self.api(
                        "DELETE", f"/users/{username}/tokens/{token['id']}", auth=auth
                    )
                )
        created = _ok(
            self.api(
                "POST",
                f"/users/{username}/tokens",
                auth=auth,
                body={"name": PROVISIONING_TOKEN_NAME, "scopes": ["all"]},
            )
        )
        return str(created["sha1"])

    def ensure_oauth_application(
        self,
        owner: str,
        owner_password: str,
        name: str,
        redirect_uri: str,
        known: OAuthApplication | None,
    ) -> tuple[OAuthApplication, bool]:
        """Returns the application and whether this run created it.

        A client secret cannot be read back, so an application whose secret we
        no longer hold, or whose redirect URI has moved, is recreated.
        """
        auth = (owner, owner_password)
        for application in _ok(self.api("GET", "/user/applications/oauth2", auth=auth)):
            if application["name"] != name:
                continue
            if (
                known is not None
                and known.client_id == application["client_id"]
                and redirect_uri in application["redirect_uris"]
            ):
                return known, False
            _ok(
                self.api(
                    "DELETE",
                    f"/user/applications/oauth2/{application['id']}",
                    auth=auth,
                )
            )
        created = _ok(
            self.api(
                "POST",
                "/user/applications/oauth2",
                auth=auth,
                body={
                    "name": name,
                    "redirect_uris": [redirect_uri],
                    "confidential_client": True,
                },
            )
        )
        return OAuthApplication(created["client_id"], created["client_secret"]), True

    def run(self, *arguments: str, stdin: str | None = None) -> str:
        return self._compose.execute(
            self._service, *arguments, user=CONTAINER_USER, stdin=stdin
        )

    def push_commit(
        self, upstream: str, commit: str, repo: str, account: tuple[str, str]
    ) -> None:
        """Push `commit` of `upstream`, with its history, to `repo`'s main
        branch here, as `account`, a name and its token."""
        basic = base64.b64encode(f"{account[0]}:{account[1]}".encode()).decode()
        self._compose.execute(
            self._service,
            "sh",
            "-c",
            PUSH_COMMIT,
            "push",
            upstream,
            commit,
            f"{GIT_INSIDE_THE_CONTAINER}/{repo}.git",
            user=CONTAINER_USER,
            stdin=f"Authorization: Basic {basic}\n",
        )

    def api(
        self,
        method: str,
        path: str,
        *,
        auth: tuple[str, str] | None = None,
        token: str | None = None,
        body: Any = None,
        root: str = API_INSIDE_THE_CONTAINER,
    ) -> tuple[int, Any]:
        """Returns the status and the decoded body, or None for an empty one."""
        output = self._compose.execute(
            self._service,
            "curl",
            "--config",
            "-",
            stdin=curl_config(method, root + path, auth=auth, token=token, body=body),
        )
        text, _, status = output.rpartition("\n")
        try:
            code = int(status)
        except ValueError as failure:
            raise ForgejoError(f"{method} {path}: curl printed no status") from failure
        return code, json.loads(text) if text.strip() else None


def curl_config(
    method: str,
    url: str,
    *,
    auth: tuple[str, str] | None,
    token: str | None,
    body: Any,
) -> str:
    lines = [
        f"url = {_quoted(url)}",
        f"request = {_quoted(method)}",
        "silent",
        "show-error",
        'header = "Accept: application/json"',
        'write-out = "\\n%{http_code}"',
    ]
    if auth is not None:
        lines.append(f"user = {_quoted(f'{auth[0]}:{auth[1]}')}")
    if token is not None:
        lines.append(f"header = {_quoted(f'Authorization: token {token}')}")
    if body is not None:
        lines.append('header = "Content-Type: application/json"')
        lines.append(f"data = {_quoted(json.dumps(body))}")
    return "\n".join(lines) + "\n"


def _quoted(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _ok(answer: tuple[int, Any]) -> Any:
    status, body = answer
    if status >= 400:
        raise ForgejoError(f"Forgejo answered {status}: {str(body)[:200]}")
    return body

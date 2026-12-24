"""The proxy's own nginx with its real configuration, started once from
compose.services.yaml, with a stand-in for every server behind it (`stand_in.py`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, HTTPMessage
from pathlib import Path
from typing import Any

import pytest

from bootstrap import envfile

DEPLOY = Path(__file__).resolve().parents[3] / "deploy"
APP = "app.test"
SIGN_IN = "forgejo.test"
"""Forgejo's own host name, where people sign in and grading machines read."""
ARTIFACT_MAX = 9 << 20
STREAMS = 4
"""The live streams the whole site holds, more than one address may."""
STREAMS_PER_ADDRESS = 2
FRONT = "127.0.9.9"
"""The address, inside the proxy's container, of the https front it trusts."""
EXEC_IMAGE = f"{SIGN_IN}/unicon/primitive-exec@sha256:" + "0" * 64


@dataclass(frozen=True)
class Answer:
    status: int
    headers: HTTPMessage
    body: bytes
    asked: dict[str, dict[str, Any]]
    """What each server behind the proxy was asked, by its name."""


@dataclass
class Proxy:
    compose: list[str]
    port: int = field(init=False)
    bursts: int = 0

    def run(self, *arguments: str) -> str:
        done = subprocess.run(
            [*self.compose, *arguments], cwd=DEPLOY, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    def connect(
        self,
        method: str,
        path: str,
        *,
        host: str = APP,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        claims: int | None = None,
        answers: Mapping[str, Any] | None = None,
    ) -> HTTPConnection:
        """Send one request, its path exactly as given. `claims` is a length
        its headers give and no body follows; `answers` is what each server
        behind the proxy answers it with."""
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        length = claims if claims is not None else None if body is None else len(body)
        sent = {
            "Host": host,
            "X-Answers": json.dumps(answers or {}),
            **({} if length is None else {"Content-Length": str(length)}),
            **(headers or {}),
        }
        for name, value in sent.items():
            connection.putheader(name, value)
        connection.endheaders(body)
        return connection

    def ask(
        self,
        method: str,
        path: str,
        headers: Mapping[str, str] | None = None,
        **sent: Any,
    ) -> Answer:
        name = uuid.uuid4().hex
        connection = self.connect(
            method, path, headers={"X-Ask": name, **(headers or {})}, **sent
        )
        got = connection.getresponse()
        answer = got.status, got.headers, got.read()
        if "claims" in sent:
            connection.close()
        # On the same connection when it can be, so that nginx has logged the
        # request by the time this returns.
        connection.request("GET", f"/api/received/{name}", headers={"Host": APP})
        asked = json.loads(connection.getresponse().read())
        connection.close()
        return Answer(*answer, asked)

    def burst(
        self,
        times: int,
        method: str,
        path: str,
        *,
        source: str | None = None,
        headers: Sequence[str] = (),
    ) -> Counter[int]:
        """How a path on the sign-in host answers that many requests at once
        from one address, which nothing else uses, so that no other test is
        slowed by them."""
        self.bursts += 1
        source = source or f"127.0.1.{self.bursts}"
        curl = "curl --silent --parallel --parallel-max 50 --output /dev/null"
        numbered = f"{path}{'&' if '?' in path else '?'}n=[1-{times}]"
        answers = self.run(
            *f"exec -T proxy {curl} --interface {source} --request {method}".split(),
            *("--write-out", "%{http_code}\\n", "--header", f"Host: {SIGN_IN}"),
            *(part for header in headers for part in ("--header", header)),
            f"http://127.0.0.1{numbered}",
        )
        return Counter(int(status) for status in answers.split())

    def asked_so_far(self, name: str) -> dict[str, dict[str, Any]]:
        """What the servers have been asked by the request whose `X-Ask` this
        is, though it may not be over."""
        connection = self.connect("GET", f"/api/received/{name}")
        asked: dict[str, dict[str, Any]] = json.loads(connection.getresponse().read())
        connection.close()
        return asked

    def log(self, name: str) -> str:
        connection = self.connect("GET", f"/api/logs/{name}.log")
        text = connection.getresponse().read().decode()
        connection.close()
        return text


def _settings() -> str:
    """What the proxy runs on, with a word for all else compose asks for."""
    required = envfile.required([DEPLOY / "compose.services.yaml"])
    settings = dict.fromkeys(required, "unset") | {
        "FORGEJO_DOMAIN": SIGN_IN,
        "UNICON_PUBLIC_URL": f"http://{APP}",
        "UNICON_ARTIFACT_MAX_BYTES": str(ARTIFACT_MAX),
        "UNICON_LIVE_STREAMS": str(STREAMS),
        "UNICON_LIVE_STREAMS_PER_ADDRESS": str(STREAMS_PER_ADDRESS),
        "UNICON_TRUSTED_FRONT": FRONT,
        "UNICON_EXEC_IMAGE": EXEC_IMAGE,
    }
    return "".join(f"{key}={value}\n" for key, value in settings.items())


def _docker_answers() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


@pytest.fixture(scope="session")
def proxy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Proxy]:
    if not _docker_answers():
        assert "CI" not in os.environ, "Docker does not answer"
        pytest.skip("the proxy's tests run its nginx in Docker, which does not answer")
    settings = tmp_path_factory.mktemp("proxy") / ".env"
    settings.write_text(_settings())
    command = (
        f"docker compose -p deploy-test-{os.getpid()} "
        "-f compose.services.yaml -f ../tests/deploy/proxy/compose.yaml --env-file"
    )
    proxy = Proxy([*command.split(), str(settings)])
    try:
        proxy.run("up", "-d", "proxy", "stand-in")
        proxy.port = int(proxy.run("port", "proxy", "80").rpartition(":")[2])
        _wait(proxy)
        yield proxy
    finally:
        proxy.run("down", "--volumes", "--timeout", "0")


def _wait(proxy: Proxy) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if proxy.ask("GET", "/").asked.keys() == {"frontend"}:
                return
        except OSError, HTTPException, ValueError:
            pass
        time.sleep(0.1)
    raise AssertionError(proxy.run("logs", "proxy", "stand-in"))

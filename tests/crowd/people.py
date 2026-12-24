"""The contestants: accounts made once and kept in a file, sessions and all, so that
one crowd serves every run. They sign in over plain HTTP, since a browser for each
of a thousand people takes hours and would measure the browser."""

from __future__ import annotations

import ipaddress
import json
import re
import secrets
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

import httpx
from playwright.sync_api import APIRequestContext

from tests.e2e import api, stack
from tests.examples.people import Answer, Person, Request

AT_ONCE = 4
HIDDEN = re.compile(r'<input type="hidden" name="(\w+)" value="([^"]*)"')
SESSION = "unicon_session"


@dataclass(frozen=True)
class Member:
    username: str
    user: int
    cookies: dict[str, str] = field(repr=False)

    def person(self, request: object | None = None) -> Person:
        """Calls the API over `request`, or over a connection of its own."""
        caller = api.Caller.__new__(api.Caller)
        caller.request = cast(APIRequestContext, request or Request(self.cookies))
        caller.headers = api.ORIGIN | {"X-Unicon-User": str(self.user)}
        return Person(self.username, caller)


class Once:
    """The part of Playwright's request context the API helpers use, each request
    sent once: the examples' asks a busy site again by itself."""

    def __init__(self, cookies: Mapping[str, str]) -> None:
        self._client = httpx.Client(cookies=dict(cookies), timeout=120)

    def get(self, url: str) -> Answer:
        return self.fetch(url)

    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        data: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> Answer:
        if data is None or isinstance(data, bytes):
            sent = self._client.request(method, url, content=data, headers=headers)
        else:
            sent = self._client.request(method, url, json=data, headers=headers)
        return Answer(sent)


def address(number: int) -> dict[str, str]:
    """An address of one's own, which counts on a site that trusts this computer
    as the front before its proxy (`UNICON_TRUSTED_FRONT`)."""
    return {"X-Forwarded-For": str(ipaddress.ip_address("10.0.0.1") + number)}


def sign_in(
    username: str, password: str, headers: Mapping[str, str], patient: bool = False
) -> tuple[Member, list[float]]:
    """A first sign-in, by the forms a browser would send, and how long each
    answer took. A `patient` one sends a form again while the site says it had
    too many from this address, as when runs follow one another."""
    waits: list[float] = []

    def timed(response: httpx.Response) -> httpx.Response:
        assert response.is_success, f"{username}: {response.status_code}"
        every = [*response.history, response]
        waits.append(sum(each.elapsed.total_seconds() for each in every))
        return response

    def post(url: httpx.URL, form: dict[str, str]) -> httpx.Response:
        while (got := browser.post(url, data=form)).status_code == 429 and patient:
            time.sleep(5)
        return timed(got)

    fresh = f"Pw-{secrets.token_hex(8)}"
    with httpx.Client(headers=headers, follow_redirects=True, timeout=120) as browser:
        page = timed(browser.get(f"{stack.APP}/api/v1/auth/login?next=/"))
        page = post(page.url, {"user_name": username, "password": password})
        page = post(page.url, {"password": fresh, "retype": fresh})
        consent = dict(HIDDEN.findall(page.text)) | {"granted": "true"}
        post(page.url.join("/login/oauth/grant"), consent)
        session = browser.cookies.get(SESSION)
        assert session, f"{username} was not signed in"
        user = timed(browser.get(f"{api.API}/me")).json()["user"]["id"]
    return Member(username, user, {SESSION: session}), waits


class Crowd:
    """The first of it is the organiser."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self.members: list[Member] = []
        if file.exists():
            self.members = [Member(**each) for each in json.loads(file.read_text())]

    @property
    def organiser(self) -> Person:
        return self.members[0].person()

    def contestants(self, count: int) -> list[Member]:
        return self.members[1 : count + 1]

    def grow(self, count: int) -> None:
        """Until it has `count` contestants, saved as it grows: a run that stops
        halfway goes on from there."""
        stamp = f"{int(time.time()) % 10**8:08d}"

        def join(number: int) -> Member:
            username = f"load{stamp}n{number}"
            password = stack.create_account(username)
            return sign_in(username, password, address(number), patient=True)[0]

        with ThreadPoolExecutor(AT_ONCE) as pool:
            for member in pool.map(join, range(len(self.members), count + 1)):
                self.members.append(member)
                if len(self.members) % 25 == 0:
                    self._save()
                    print(f"{len(self.members)} people", flush=True)
        self._save()

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.touch(mode=0o600)
        self._file.write_text(json.dumps([asdict(each) for each in self.members]))

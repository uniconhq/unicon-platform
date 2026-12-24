"""The people who play it: accounts made for one run and signed in once in a
browser, then calling the API over connections any thread may use, so that many
contests can run side by side."""

from __future__ import annotations

import io
import json as jsons
import re
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import APIRequestContext, Route, sync_playwright

from tests.e2e import api, stack

SIGN_INS_AT_ONCE = 4
TOO_BUSY = (502, 503, 504)
too_busy: list[str] = []
"""Each time the site was too busy to answer, and what it was asked."""
ADDRESSES = {
    "": "s{n}@student.veldhuis.edu",
    "cs.larkfield.edu": "s{n}@larkfield.edu",
    "*.academy.sg": "s{n}@north.academy.sg",
    "lakeside.edu": "s{n}@lakeside.edu",
    "*.straits.edu": "s{n}@maths.straits.edu",
}
"""An address for each sign-up that asks for one, by its first domain. The
first fits every other sign-up, an email pattern among them."""


class Answer:
    """httpx's answer, by the names Playwright gives one."""

    def __init__(self, response: httpx.Response) -> None:
        self.ok = response.is_success
        self.status = response.status_code
        self.headers = response.headers
        self._response = response

    def text(self) -> str:
        return self._response.text

    def json(self) -> Any:
        return self._response.json()


class Request:
    """The part of Playwright's request context the API helpers use."""

    def __init__(
        self, cookies: Mapping[str, str], transport: httpx.BaseTransport | None = None
    ) -> None:
        self._client = httpx.Client(
            cookies=dict(cookies),
            timeout=httpx.Timeout(600, connect=30),
            transport=transport or httpx.HTTPTransport(retries=3),
        )

    def get(self, url: str) -> Answer:
        return self.fetch(url)

    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        data: object = None,
        headers: Mapping[str, str] | None = None,
    ) -> Answer:
        """Asked again after a moment while the site is too busy to answer, as
        it tells people to: a submission sent twice counts once."""
        sent = dict(headers or {})
        if data is not None and not isinstance(data, bytes):
            data = jsons.dumps(data).encode()
            sent["Content-Type"] = "application/json"
        tries = 6
        while True:
            # Read piece by piece: a socket takes less than 2 GB at once.
            body = None if data is None else io.BytesIO(data)
            got = self._client.request(method, url, content=body, headers=sent)
            tries -= 1
            if got.status_code not in TOO_BUSY or not tries:
                return Answer(got)
            asked = f"{method} {urlsplit(url).path}"
            too_busy.append(f"{time.strftime('%X')} {got.status_code} {asked}")
            time.sleep(5)


def _caller(cookies: Mapping[str, str], headers: Mapping[str, str]) -> api.Caller:
    caller = api.Caller.__new__(api.Caller)
    caller.request = cast(APIRequestContext, Request(cookies))
    caller.headers = dict(headers)
    return caller


@dataclass(frozen=True)
class Person:
    username: str
    caller: api.Caller


class People:
    """A run's accounts. One person takes part in many contests at once, as
    they may on the site."""

    def __init__(self, needed: Mapping[str, int]) -> None:
        """`needed` is how many people each kind of address must have."""
        self.stamp = f"{int(time.time()) % 10**8:08d}"
        self.nobody = _caller({}, {})
        wanted = {
            "organiser": f"organiser{self.stamp}@unicon.invalid",
            "outsider": f"outsider{self.stamp}@unicon.invalid",
        }
        for index, (kind, address) in enumerate(ADDRESSES.items()):
            for n in range(needed.get(kind, 0)):
                email = address.format(n=f"{self.stamp}{index}{n:02d}")
                wanted[f"{kind}{n}"] = email
        numbered = enumerate(wanted.items())
        shares: list[list[tuple[str, str, str]]] = [[] for _ in range(SIGN_INS_AT_ONCE)]
        for n, (key, email) in numbered:
            username = f"w{self.stamp}n{n}"
            shares[n % SIGN_INS_AT_ONCE].append((key, username, email))
        self._people: dict[str, Person] = {}
        with ThreadPoolExecutor(SIGN_INS_AT_ONCE) as pool:
            for made in pool.map(_sign_in, shares):
                self._people |= made
        self.organiser = self._people["organiser"]
        self.outsider = self._people["outsider"]

    def of(self, kind: str) -> list[Person]:
        numbered = (f"{kind}{n}" for n in range(len(self._people)))
        return [self._people[key] for key in numbered if key in self._people]


def _patiently(route: Route) -> None:
    """A sign-in's form is sent again while the site says it had too many from
    this address, as when many people sign in or runs follow one another."""
    if route.request.method != "POST":
        route.continue_()
        return
    while (got := route.fetch(max_redirects=0)).status == 429:
        time.sleep(5)
    route.fulfill(response=got)


def _sign_in(wanted: list[tuple[str, str, str]]) -> dict[str, Person]:
    """In a browser of its own, since Playwright's is one thread's."""
    made = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for key, username, email in wanted:
                context = browser.new_context()
                context.route(re.compile(r"/login|/change_password"), _patiently)
                page = context.new_page()
                page.set_default_timeout(300_000)
                stack.sign_in(page, username, stack.create_account(username, email))
                headers = api.Caller.of(page).headers
                held = context.cookies(stack.APP)
                cookies = {c["name"]: c["value"] for c in held}
                made[key] = Person(username, _caller(cookies, headers))
                context.close()
        finally:
            browser.close()
    return made

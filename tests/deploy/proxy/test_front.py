"""Behind something that ends https, the proxy takes each person's address and
https from that front's headers, and from nobody else's."""

from __future__ import annotations

import json
import uuid
from email import message_from_string
from email.message import Message

import pytest

from tests.deploy.proxy.conftest import APP, FRONT, SIGN_IN, Proxy

PERSON = "203.0.113.7"
VISITOR = "127.0.9.8"
"""An address the proxy is not told to trust."""


def ask(
    proxy: Proxy, source: str, path: str, *headers: str, host: str = APP
) -> tuple[Message, dict[str, str]]:
    """The answer's headers, and those the server behind the proxy was sent,
    for a request from `source`."""
    name = uuid.uuid4().hex
    given = [f"Host: {host}", f"X-Ask: {name}", *headers]
    answer = proxy.run(
        *f"exec -T proxy curl --silent --head --interface {source}".split(),
        *(part for header in given for part in ("--header", header)),
        f"http://127.0.0.1{path}",
    )
    connection = proxy.connect("GET", f"/api/received/{name}")
    asked = json.loads(connection.getresponse().read())
    connection.close()
    [sent] = [server["headers"] for server in asked.values()] or [{}]
    return message_from_string(answer.partition("\n")[2].replace("\r", "")), sent


# A front puts the address it was reached from last, after whatever a visitor
# wrote there.
@pytest.mark.parametrize("before", ["", "198.51.100.1, "])
def test_the_fronts_word_is_taken_for_who_asks_and_for_https(
    proxy: Proxy, before: str
) -> None:
    said = f"X-Forwarded-For: {before}{PERSON}", "X-Forwarded-Proto: https"

    answer, sent = ask(proxy, FRONT, "/api/v1/me", *said)

    assert sent["x-real-ip"] == PERSON
    assert sent["x-forwarded-for"] == PERSON
    assert sent["x-forwarded-proto"] == "https"
    assert answer["Strict-Transport-Security"]
    signed_out, _ = ask(proxy, FRONT, "/-/sign-out", *said, host=SIGN_IN)
    cookies = signed_out.get_all("Set-Cookie", [])
    assert len(cookies) == 2
    assert all(cookie.endswith("; Secure") for cookie in cookies)


def test_a_visitors_own_word_is_not_taken(proxy: Proxy) -> None:
    said = f"X-Forwarded-For: {PERSON}", "X-Forwarded-Proto: https"

    answer, sent = ask(proxy, VISITOR, "/api/v1/me", *said)

    assert sent["x-real-ip"] == VISITOR
    assert sent["x-forwarded-for"] == VISITOR
    assert sent["x-forwarded-proto"] == "http"
    assert answer["Strict-Transport-Security"] is None


def test_a_front_over_http_does_not_make_the_site_https(proxy: Proxy) -> None:
    said = f"X-Forwarded-For: {PERSON}", "X-Forwarded-Proto: http"

    answer, sent = ask(proxy, FRONT, "/api/v1/me", *said)

    assert sent["x-forwarded-proto"] == "http"
    assert answer["Strict-Transport-Security"] is None


def test_each_person_behind_the_front_has_a_sign_in_limit_of_their_own(
    proxy: Proxy,
) -> None:
    def posts(person: str, times: int) -> int:
        """How many of a person's form posts the proxy let through."""
        said = (f"X-Forwarded-For: {person}",)
        return proxy.burst(times, "POST", "/user/login", source=FRONT, headers=said)[
            200
        ]

    assert 240 <= posts("203.0.113.8", 400) < 260
    assert posts("203.0.113.9", 200) == 200

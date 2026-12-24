"""The door the events hook pushes events through: it checks the signature
and the size, and needs no Origin, since Forgejo sends none.
"""

import hashlib
import hmac
from collections.abc import AsyncIterator

import httpx
import pytest

from unicon.services.events import EVENTS_PATH
from unicon.testing import Setup

BODY = b'{"ref": "refs/heads/main"}'
MIB = 1024 * 1024


@pytest.fixture
def door(held_setup: Setup) -> tuple[str, bytes]:
    return EVENTS_PATH, held_setup.settings.event_secret.get_secret_value().encode()


def _signed(secret: bytes, body: bytes = BODY) -> str:
    return hmac.new(secret, body, hashlib.sha256).hexdigest()


async def test_a_signed_event_is_let_in_without_an_origin(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door

    admitted = await client.post(
        path, content=BODY, headers={"X-Forgejo-Signature": _signed(secret)}
    )

    assert admitted.status_code == 204


async def test_the_older_signature_header_is_read_too(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door

    admitted = await client.post(path, content=BODY, headers={"X-Gitea-Signature": _signed(secret)})

    assert admitted.status_code == 204


@pytest.mark.parametrize(
    "headers",
    [{"X-Forgejo-Signature": "0" * 64}, {}],
    ids=["wrong", "missing"],
)
async def test_an_event_that_is_not_signed_with_the_secret_is_refused(
    client: httpx.AsyncClient, door: tuple[str, bytes], headers: dict[str, str]
) -> None:
    path, _ = door

    refused = await client.post(path, content=BODY, headers=headers)

    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"


async def test_a_signature_over_another_body_is_refused(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door

    refused = await client.post(
        path, content=BODY + b" ", headers={"X-Forgejo-Signature": _signed(secret)}
    )

    assert refused.status_code == 403


async def test_an_org_after_the_door_is_not_the_door(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door

    refused = await client.post(
        f"{path}/acme", content=BODY, headers={"X-Forgejo-Signature": _signed(secret)}
    )

    assert refused.status_code == 403
    assert refused.json()["code"] == "origin_mismatch"


async def test_a_body_of_exactly_one_mib_is_read(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door
    body = b"x" * MIB

    admitted = await client.post(
        path, content=body, headers={"X-Forgejo-Signature": _signed(secret, body)}
    )

    assert admitted.status_code == 204


async def test_a_body_declared_over_one_mib_is_refused(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door
    body = b"x" * (MIB + 1)

    refused = await client.post(
        path, content=body, headers={"X-Forgejo-Signature": _signed(secret, body)}
    )

    assert refused.status_code == 413
    assert refused.json()["code"] == "payload_too_large"


async def test_a_body_with_no_length_is_cut_off_past_one_mib(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door
    sent = 0

    async def chunks() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(4):
            sent += 1
            yield b"x" * (MIB // 2)

    refused = await client.post(
        path, content=chunks(), headers={"X-Forgejo-Signature": _signed(secret)}
    )

    assert refused.status_code == 413
    assert refused.json()["code"] == "payload_too_large"
    assert "content-length" not in {name.lower() for name in refused.request.headers}
    assert sent == 3


async def test_a_length_that_is_not_a_number_is_read_as_no_length(
    client: httpx.AsyncClient, door: tuple[str, bytes]
) -> None:
    path, secret = door

    admitted = await client.post(
        path,
        content=BODY,
        headers={b"X-Forgejo-Signature": _signed(secret).encode(), b"Content-Length": b"\xb2"},
    )

    assert admitted.status_code == 204

"""A locked archive is kept only when it is exactly the one its lock names."""

import hashlib
from pathlib import Path

import httpx
import pytest

from unicon.adapters.registries.download import download_locked
from unicon.domain.environment import Wheel
from unicon.domain.errors import Rejected, Unavailable

BODY = b"a wheel"


async def fetched(path: Path, answer: httpx.Response, size: int = len(BODY)) -> None:
    wheel = Wheel(
        name="six",
        version="1.17.0",
        file_name="six.whl",
        sha256=hashlib.sha256(BODY).hexdigest(),
        size=size,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: answer)) as client:
        await download_locked(client, "https://pypi.test/six.whl", path, wheel, "PyPI")


async def test_the_archive_its_lock_names_is_kept(tmp_path: Path) -> None:
    await fetched(tmp_path / "six", httpx.Response(200, content=BODY))

    assert (tmp_path / "six").read_bytes() == BODY


@pytest.mark.parametrize(
    ("body", "size", "words"),
    [
        (BODY, len(BODY) - 1, "six.whl was larger than its locked size"),
        (BODY, len(BODY) + 1, "six.whl did not match its locked size and SHA-256"),
        (b"another", len(BODY), "six.whl did not match its locked size and SHA-256"),
    ],
)
async def test_an_archive_of_another_size_or_content_is_refused(
    tmp_path: Path, body: bytes, size: int, words: str
) -> None:
    with pytest.raises(Rejected, match=words):
        await fetched(tmp_path / "six", httpx.Response(200, content=body), size)


async def test_a_registry_that_fails_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(Unavailable, match=r"Could not download six\.whl from PyPI"):
        await fetched(tmp_path / "six", httpx.Response(502))

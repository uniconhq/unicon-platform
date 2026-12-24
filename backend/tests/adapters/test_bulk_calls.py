"""Big transfers to Forgejo, the uploads into its large-file store and the
CI's artifact downloads, go over a client of their own, so however many of
them are under way, a small call still finds a connection free.
"""

import asyncio
import json
from collections.abc import AsyncIterator

from tests.adapters.conftest import CONFIG, forgejo_of
from unicon.adapters import build
from unicon.adapters.http import BULK_CALLS, BULK_TIMEOUT, CONCURRENT_CALLS
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.port.uploads import TaskPlace
from unicon.settings import ForgejoSettings, S3Settings
from unicon.testing import settings_for_tests

DIGEST = "a" * 64


async def _answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """A Forgejo that takes an upload's bytes and never answers it, and
    answers every other request at once, saying it holds `DIGEST`.
    """
    try:
        while True:
            line = await reader.readline()
            if not line:
                return
            length = 0
            while (header := await reader.readline()) not in (b"\r\n", b""):
                name, _, value = header.decode().partition(":")
                if name.lower() == "content-length":
                    length = int(value)
            if line.startswith(b"PUT "):
                await asyncio.Event().wait()
            await reader.readexactly(length)
            body = json.dumps({"objects": [{"oid": DIGEST}]}).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode()
                + body
            )
            await writer.drain()
    except asyncio.CancelledError, ConnectionError:
        return
    finally:
        writer.close()


async def _endless() -> AsyncIterator[bytes]:
    yield b"x"
    await asyncio.Event().wait()


async def test_a_small_call_answers_while_big_uploads_hold_every_connection_they_may() -> None:
    server = await asyncio.start_server(_answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    git_host = forgejo_of(CONFIG.model_copy(update={"internal_url": f"http://127.0.0.1:{port}"}))
    place = TaskPlace(TaskId("acme/spring/sum"))
    uploads = [
        asyncio.create_task(
            git_host.uploads.store(place, as_=PLATFORM, digest=DIGEST, size=2, content=_endless())
        )
        for _ in range(CONCURRENT_CALLS)
    ]
    try:
        await asyncio.sleep(0.2)
        async with asyncio.timeout(5):
            assert await git_host.uploads.holds(place, as_=PLATFORM, digest=DIGEST, size=2)
    finally:
        for each in uploads:
            each.cancel()
        await asyncio.gather(*uploads, return_exceptions=True)
        await git_host.aclose()
        server.close()


async def test_an_artifact_downloads_while_big_uploads_hold_every_connection_they_may() -> None:
    server = await asyncio.start_server(_answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    adapters = build(
        settings_for_tests(
            git_host="forgejo",
            forgejo_public_url="http://forgejo.test",
            artifact_max_bytes=1024**3,
            forgejo=ForgejoSettings(
                internal_url=f"http://127.0.0.1:{port}",
                admin_token="admin",
                oauth_client_id="client",
                oauth_client_secret="secret",
                platform_account="platform",
            ),
            s3=S3Settings(endpoint="http://garage:3900", access_key="key", secret_key="secret"),
        ),
        sign_in_redirect_uri="http://app.test/cb",
    )
    place = TaskPlace(TaskId("acme/spring/sum"))
    uploads = [
        asyncio.create_task(
            adapters.uploads.store(place, as_=PLATFORM, digest=DIGEST, size=2, content=_endless())
        )
        for _ in range(BULK_CALLS)
    ]
    try:
        await asyncio.sleep(0.2)
        async with asyncio.timeout(5):
            read = b"".join(
                [
                    chunk
                    async for chunk in adapters.grading.artifact_zip(TaskId("acme/spring/sum"), 1)
                ]
            )
        assert DIGEST.encode() in read
    finally:
        for each in uploads:
            each.cancel()
        await asyncio.gather(*uploads, return_exceptions=True)
        await adapters.aclose()
        server.close()


async def test_an_upload_and_the_commit_that_names_packages_are_waited_for_longest() -> None:
    git_host = forgejo_of()
    try:
        assert git_host.bulk._client.timeout == BULK_TIMEOUT
    finally:
        await git_host.aclose()

"""The retrying HTTP client the adapters that speak HTTP share, each over its
own service: `Http[C]`, for calls made as a `C`. It signs each request for
whoever the call is made as, through the adapter's own `Auth`, retries a
server that is busy, and turns every refusal into one of the port's five
errors.

A retry never makes something twice. Every method but POST sets a state, so
reading, putting, patching and deleting are retried on a busy server or a
lost answer alike. A POST creates something, so it is retried only when
nothing was done with it: the connection failed before anything was sent, or
the server answered 429, too many requests, which turns a call away unread;
a POST the server answered with a 5xx, or whose answer was lost, is
`Unavailable` at once, and the step that sent it finds on its next run
whether the thing was made.

Each client keeps at most `CONCURRENT_CALLS` connections, so at most that
many calls are in flight to one service from a process, and each kind of
big transfer, a large file's upload and an artifact's download, which hold
a connection for minutes, has a client keeping `BULK_CALLS` of its own, so
they never take the connections every small call needs, nor each other's;
a call waits for a free one in order, for the pool timeout at most, and is
`Unavailable` after that without being asked again, since asking again
would put it behind every call that came after it. A connection is free again once its response is
closed: a plain request reads its body whole and closes it, and a stream
closes when its block ends.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterable, Mapping
from contextlib import aclosing
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from unicon.domain.errors import Conflict, Forbidden, NotFound, Rejected, Unavailable
from unicon.log import get_logger

log = get_logger(__name__)

CONCURRENT_CALLS = 8
BULK_CALLS = 4
TIMEOUT = httpx.Timeout(10.0, connect=5.0, pool=30.0)
BULK_TIMEOUT = httpx.Timeout(60.0, connect=5.0, pool=30.0)
COMMIT_SECONDS = 10.0
COMMIT_SECONDS_A_FILE = 0.1
COMMIT_SECONDS_MOST = 240.0
"""Less than the 300 seconds the proxy waits for the backend."""
RETRIES = 3
BACKOFF_SECONDS = 0.2
PAGE_SIZE = 50
MAX_PAGES = 200

SERVER_ERROR = 500
CREATES = frozenset({"POST"})
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout)
TOO_MANY = 429
NOT_FOUND = 404
FORBIDDEN = (401, 403)
CONFLICT = 409
ALREADY_EXISTS = "already exists"
LOST_PUSH = "cannot lock ref"
"""In Forgejo's 403 to the later of two writes to one branch at once."""
STOPPING = "Internal Server Connection Error"
"""In Forgejo's 403 to a write it cannot finish, as while it stops."""

Params = Mapping[str, str | int]


class Endless(Unavailable):
    """A list of more than `MAX_PAGES` pages."""


DOT_SEGMENTS = frozenset({"", ".", ".."})


def segment(value: str) -> str:
    """One segment of a request's path holding a name, quoted whole, so a
    `/`, `?`, `#` or `%` in it stays part of the name and never reaches
    another endpoint. `NotFound` for an empty name, `.` or `..`, which a path
    resolves away and which name nothing at the host.
    """
    if value in DOT_SEGMENTS:
        raise NotFound(f"{value!r} names nothing")
    return quote(value, safe="")


def file_path(path: str) -> str:
    """A file's or a folder's path inside a request's path, each of its
    segments quoted as `segment` quotes a name, empty ones left out, so the
    empty path is the repository's root.
    """
    return "/".join(segment(part) for part in path.split("/") if part)


class Auth[C](Protocol):
    async def header(self, as_: C) -> str:
        """The `Authorization` value for a call made as `as_`."""
        ...


class Http[C]:
    def __init__(
        self,
        client: httpx.AsyncClient,
        auth: Auth[C],
        *,
        retries: int = RETRIES,
        backoff_seconds: float = BACKOFF_SECONDS,
    ) -> None:
        self._client = client
        self._auth = auth
        self._retries = retries
        self._backoff = backoff_seconds

    async def call(
        self,
        as_: C,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Params | None = None,
        wait: httpx.Timeout | None = None,
    ) -> httpx.Response:
        """One request as `as_`, refused as one of the five errors."""
        headers = {"Authorization": await self._auth.header(as_)}
        return await self.request(
            method, path, json=json, params=params, headers=headers, wait=wait
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        params: Params | None = None,
        headers: Mapping[str, str] | None = None,
        wait: httpx.Timeout | None = None,
    ) -> httpx.Response:
        """One request with the headers given, retried while the server is
        busy, refused as one of the five errors. It waits as long as the
        client does unless given its own `wait`.
        """
        response = await self._send(
            method, path, json=json, data=data, params=params, headers=headers, wait=wait
        )
        if response.is_success:
            return response
        raise refusal(response)

    async def authorization(self, as_: C) -> str:
        """The `Authorization` value a call as `as_` carries, for a request
        someone else makes on its behalf.
        """
        return await self._auth.header(as_)

    async def read_capped(
        self, as_: C, path: str, *, params: Params | None, max_size: int
    ) -> bytes:
        """The body of a GET as `as_`, read only while it stays within
        `max_size` bytes: `Rejected` past that, before the rest is read, so a
        big file never sits in memory whole. Not retried.
        """
        body = bytearray()
        async with aclosing(self.stream(as_, path, params=params)) as chunks:
            async for chunk in chunks:
                body.extend(chunk)
                if len(body) > max_size:
                    raise Rejected(f"{path} is larger than {max_size} bytes")
        return bytes(body)

    async def read_prefix(self, as_: C, path: str, *, params: Params | None, size: int) -> bytes:
        """The first `size` bytes of a GET's body as `as_`, or the whole body
        when it is shorter, asked for as a range. A server may answer the
        range or the whole body, so the read stops at `size` bytes either way
        and closes the connection, and a large file is never refused. Not
        retried.
        """
        body = bytearray()
        ranged = {"Range": f"bytes=0-{size - 1}"}
        async with aclosing(self.stream(as_, path, params=params, headers=ranged)) as chunks:
            async for chunk in chunks:
                body.extend(chunk)
                if len(body) >= size:
                    break
        return bytes(body[:size])

    async def stream(
        self,
        as_: C,
        path: str,
        *,
        params: Params | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> AsyncGenerator[bytes]:
        """A GET's body as `as_`, in chunks, read only as far as the caller
        reads; its connection is free again once the caller closes it. Not
        retried."""
        sent = {**(headers or {}), "Authorization": await self._auth.header(as_)}
        try:
            async with self._client.stream("GET", path, params=params, headers=sent) as response:
                if response.status_code >= SERVER_ERROR:
                    raise Unavailable(f"{path} answered {response.status_code}")
                if not response.is_success:
                    await response.aread()
                    raise refusal(response)
                async for chunk in response.aiter_bytes():
                    yield chunk
        except httpx.HTTPError as exc:
            raise Unavailable(f"no answer from {path}: {type(exc).__name__}") from exc

    async def put_stream(
        self, path: str, content: AsyncIterable[bytes], *, headers: Mapping[str, str]
    ) -> None:
        """A one-shot upload; a streamed body is never silently replayed."""
        try:
            response = await self._client.put(path, content=content, headers=headers)
        except httpx.HTTPError as exc:
            raise Unavailable(
                f"the large-file transfer did not complete: {type(exc).__name__}"
            ) from exc
        if not response.is_success:
            raise refusal(response)

    async def get_all(self, as_: C, path: str, /, **params: str | int) -> list[dict[str, Any]]:
        """Every page of a list endpoint, `params` its query, which may name a
        `path` of its own, such as one file's history.
        """
        collected: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            response = await self.call(
                as_, "GET", path, params={**params, "limit": PAGE_SIZE, "page": page}
            )
            batch: list[dict[str, Any]] = response.json()
            collected.extend(batch)
            if len(batch) < PAGE_SIZE:
                return collected
        raise Endless(f"{path} did not end within {MAX_PAGES} pages")

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json: Any,
        data: Mapping[str, str] | None,
        params: Params | None,
        headers: Mapping[str, str] | None,
        wait: httpx.Timeout | None,
    ) -> httpx.Response:
        for attempt in range(self._retries + 1):
            try:
                response = await self._client.request(
                    method,
                    path,
                    json=json,
                    data=data,
                    params=params,
                    headers=headers,
                    timeout=wait or self._client.timeout,
                )
            except httpx.PoolTimeout as exc:
                raise Unavailable(f"no connection free for {path}") from exc
            except httpx.HTTPError as exc:
                if attempt == self._retries or not _may_resend(method, exc):
                    raise Unavailable(f"no answer from {path}: {type(exc).__name__}") from exc
                await self.pause(attempt)
                continue
            turned_away = response.status_code == TOO_MANY
            if response.status_code < SERVER_ERROR and not turned_away:
                return response
            if attempt == self._retries or (method in CREATES and not turned_away):
                raise Unavailable(f"{path} answered {response.status_code}: {message_of(response)}")
            await self.pause(attempt)
        raise Unavailable(f"no answer from {path}")

    async def pause(self, attempt: int) -> None:
        """The wait before try `attempt` + 2 of something, doubling each time."""
        log.debug("http.retry", attempt=attempt + 1)
        await asyncio.sleep(self._backoff * (2**attempt))


def _may_resend(method: str, failure: httpx.HTTPError) -> bool:
    """Whether a request that failed on the way may be sent again: any that
    sets a state, and a create only when it never left.
    """
    return method not in CREATES or isinstance(failure, NOT_SENT)


def new_client(
    base_url: str, *, timeout: httpx.Timeout = TIMEOUT, calls: int = CONCURRENT_CALLS
) -> httpx.AsyncClient:
    limits = httpx.Limits(max_connections=calls, max_keepalive_connections=calls)
    return httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, limits=limits)


def commit_timeout(files: int) -> httpx.Timeout:
    """How long a commit of `files` files is waited for."""
    seconds = min(COMMIT_SECONDS + files * COMMIT_SECONDS_A_FILE, COMMIT_SECONDS_MOST)
    return httpx.Timeout(TIMEOUT.connect, read=seconds, write=TIMEOUT.write, pool=TIMEOUT.pool)


def message_of(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict):
        for key in ("message", "error_description", "error"):
            if isinstance(body.get(key), str):
                return str(body[key])
    return response.text[:200]


def refusal(response: httpx.Response) -> Exception:
    detail = message_of(response)
    if response.status_code == NOT_FOUND:
        return NotFound(detail or "not found")
    if STOPPING in detail:
        return Unavailable(detail)
    if LOST_PUSH in detail:
        return Conflict(detail)
    if response.status_code in FORBIDDEN:
        return Forbidden(detail or "refused for this identity")
    if response.status_code == TOO_MANY:
        return Unavailable(detail or "too many requests")
    if response.status_code == CONFLICT or ALREADY_EXISTS in detail:
        return Conflict(detail or "conflict")
    return Rejected(detail or f"answered {response.status_code}", **_oauth_members(response))


def _oauth_members(response: httpx.Response) -> dict[str, str]:
    """The `error` member of an OAuth refusal, carried on the error so the
    sign-in code can tell a spent grant from a wrong registration.
    """
    try:
        body = response.json()
    except ValueError:
        return {}
    if isinstance(body, dict) and isinstance(body.get("error"), str):
        return {"error": str(body["error"])}
    return {}


def json_of(response: httpx.Response) -> dict[str, Any]:
    payload: dict[str, Any] = response.json()
    return payload


def list_of(response: httpx.Response) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = response.json()
    return payload

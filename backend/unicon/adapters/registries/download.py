"""An archive downloaded from its registry, never past the size it may be,
and hashed once it is on disk."""

import asyncio
import hashlib
from pathlib import Path

import httpx

from unicon.domain.environment import CondaPiece, Wheel
from unicon.domain.errors import Rejected, Unavailable, UniconError


async def download(
    client: httpx.AsyncClient,
    url: str,
    path: Path,
    *,
    name: str,
    source: str,
    most: int,
    larger: UniconError,
) -> int:
    """The size of what `url` holds, written to `path`; `larger` is raised
    once it passes `most` bytes."""
    size = 0
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            with path.open("wb") as output:
                async for chunk in response.aiter_bytes(1024 * 1024):
                    size += len(chunk)
                    if size > most:
                        raise larger
                    output.write(chunk)
    except httpx.HTTPError as error:
        raise Unavailable(f"Could not download {name} from {source}.") from error
    return size


async def download_locked(
    client: httpx.AsyncClient, url: str, path: Path, piece: CondaPiece | Wheel, source: str
) -> None:
    size = await download(
        client,
        url,
        path,
        name=piece.file_name,
        source=source,
        most=piece.size,
        larger=Rejected(f"{piece.file_name} was larger than its locked size."),
    )
    if size != piece.size or await asyncio.to_thread(hashed, path) != piece.sha256:
        raise Rejected(f"{piece.file_name} did not match its locked size and SHA-256.")


def hashed(path: Path, algorithm: str = "sha256") -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, algorithm).hexdigest()

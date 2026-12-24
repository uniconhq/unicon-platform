"""The packages a lock names, stored in the running Forgejo and pointed at by a
branch of their own.
"""

import secrets
from collections.abc import AsyncIterator
from hashlib import sha256

import httpx

from tests.live.conftest import LIVE
from unicon.domain.identity import PLATFORM
from unicon.domain.uploads import pointer_text
from unicon.port.uploads import PackagePlace
from unicon.runtime.setup import Setup

pytestmark = LIVE
BRANCHES = "/api/v1/repos/unicon/packages/branches"


async def test_a_locks_pieces_are_named_on_one_branch_however_often_they_are_named(
    live_setup: Setup, admin: httpx.Client
) -> None:
    uploads = live_setup.adapters.uploads
    content = secrets.token_bytes(64)
    digest = sha256(content).hexdigest()
    pieces = {digest: len(content)}

    async def chunks() -> AsyncIterator[bytes]:
        yield content

    assert await uploads.missing(PackagePlace(), as_=PLATFORM, objects=pieces) == {digest}
    await uploads.store(
        PackagePlace(), as_=PLATFORM, digest=digest, size=len(content), content=chunks()
    )
    assert await uploads.missing(PackagePlace(), as_=PLATFORM, objects=pieces) == set()
    assert not await uploads.names_packages(pieces)

    before = _branches(admin)
    await uploads.name_packages(pieces)
    await uploads.name_packages(pieces)

    assert await uploads.names_packages(pieces)
    (made,) = _branches(admin) - before
    try:
        raw = admin.get(f"/api/v1/repos/unicon/packages/raw/{digest}", params={"ref": made})
        assert raw.content == pointer_text(digest, len(content))
    finally:
        admin.delete(f"{BRANCHES}/{made}")


def _branches(admin: httpx.Client) -> set[str]:
    return {each["name"] for each in admin.get(BRANCHES, params={"limit": 50}).json()}

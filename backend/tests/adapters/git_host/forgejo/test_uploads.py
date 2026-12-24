from typing import Any, cast

import httpx

from unicon.adapters.git_host.forgejo.uploads import ForgejoUploads
from unicon.domain.identity import PLATFORM
from unicon.port.uploads import PackagePlace


async def test_asking_for_no_object_finds_none_missing() -> None:
    """Forgejo answers a batch of none with `null`, not with an empty list."""

    class Forgejo:
        async def request(self, *_: Any, **given: Any) -> httpx.Response:
            return httpx.Response(200, json={"objects": given["json"]["objects"] or None})

    uploads = ForgejoUploads(cast(Any, Forgejo()), "token")

    assert await uploads.missing(PackagePlace(), as_=PLATFORM, objects={}) == set()
    assert await uploads.missing(PackagePlace(), as_=PLATFORM, objects={"a" * 64: 1}) == set()

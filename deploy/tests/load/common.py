"""What every run begins with."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from tests.crowd import server
from tests.crowd.people import Crowd

FEW = 60
"""As many as one address may sign in at once (`proxy/nginx.conf`)."""


def folder_of(top: Path, name: str) -> Path:
    folder = top / f"{time.strftime('%H%M%S')}-{name}"
    folder.mkdir(parents=True)
    print(f"everything of this run is in {folder}", flush=True)
    return folder


def crowd_of(top: Path, count: int) -> Crowd:
    trusted = server.compose("exec", "-T", "proxy", "printenv", "TRUSTED_FRONT")
    if trusted.strip() == "255.255.255.255" and count > FEW:
        sys.exit(
            "Everyone here would share one address, and its limits. Set "
            "UNICON_TRUSTED_FRONT in .env to the address this computer's own "
            "requests have in `docker compose logs proxy`, and run bootstrap again."
        )
    crowd = Crowd(top / "people.json")
    crowd.grow(count)
    return crowd

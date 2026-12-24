"""Many small files at once, then a few of 500 MB, each through the door a
contestant's page sends them by."""

from __future__ import annotations

import hashlib
import os
import secrets
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from tests.crowd import contest as contests
from tests.crowd.contest import Contest
from tests.crowd.people import SESSION, Member
from tests.e2e import api, stack
from tests.examples import site
from tests.load import marks
from tests.load.common import crowd_of
from tests.load.marks import Mark

SIZE = 500 * 1000 * 1000
CHUNK = 1 << 20


def run(top: Path, small: int, big: int) -> bool:
    crowd = crowd_of(top, small)
    contestants = crowd.contestants(small)
    contest = contests.make(crowd, contestants, tasks=1)
    path = contest.task(contest.tasks[0])
    with tempfile.TemporaryDirectory(dir=top) as made:
        folder = Path(made)

        def send_small(member: Member) -> None:
            file = contests.program(folder, contests.RUNS)
            site.uploaded(member.person(), path, {"code": file})

        shared = folder / "shared"
        with shared.open("wb") as file:
            for _ in range(SIZE // CHUNK):
                file.write(os.urandom(CHUNK))
        failed = {
            f"small files that failed, of {small}": _at_once(send_small, contestants),
            f"files of 500 MB that failed, of {big}": _at_once(
                lambda member: _send_big(member, contest, shared), contestants[:big]
            ),
        }
    print(*(each for told in failed.values() for each in told), sep="\n")
    return marks.told([Mark(what, 0, len(told)) for what, told in failed.items()])


def _at_once(work: Callable[[Member], None], members: list[Member]) -> list[str]:
    """What each that failed said."""

    def tried(member: Member) -> str:
        try:
            work(member)
        except (site.Refused, AssertionError, httpx.HTTPError) as failed:
            return f"{member.username}: {type(failed).__name__} {failed}"
        return ""

    began = time.monotonic()
    with ThreadPoolExecutor(len(members)) as pool:
        told = [each for each in pool.map(tried, members) if each]
    print(f"{len(members)} at once took {time.monotonic() - began:.0f} s", flush=True)
    return told


def _send_big(member: Member, contest: Contest, shared: Path) -> None:
    """The bytes every one shares after a start of its own, whose length moves
    them along, so that the store finds no block it has already."""
    start = secrets.token_bytes(32 + secrets.randbelow(CHUNK))

    def content() -> Iterator[bytes]:
        yield start
        with shared.open("rb") as file:
            while chunk := file.read(CHUNK):
                yield chunk

    digest = hashlib.sha256()
    for chunk in content():
        digest.update(chunk)
    size = len(start) + shared.stat().st_size
    caller = member.person().caller
    uploads = f"{contest.task(contest.tasks[0])}/uploads"
    asked = {"input": "code", "filename": "big.bin", "size": size}
    slot = site.send(caller, "POST", uploads, asked | {"sha256": digest.hexdigest()})
    sent = httpx.put(
        stack.APP + slot["url"],
        content=content(),
        headers=api.ORIGIN | {"Content-Length": str(size)},
        cookies={SESSION: member.cookies[SESSION]},
        timeout=600,
    )
    sent.raise_for_status()
    done = site.send(caller, "POST", f"{uploads}/{slot['id']}/complete", {})
    assert done["status"] == "verified", done

"""What people read of a contest, to compare with what they read once the site was
backed up, restarted or rebuilt."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Mapping
from typing import Any

import httpx

from tests.crowd.contest import Contest
from tests.crowd.people import Crowd, Member
from tests.e2e import stack


def reads(contest: Contest, crowd: Crowd) -> dict[str, Any]:
    """Every answer under who asked for what, and of each file its hash."""
    boards = f"{contest.path}/leaderboards"
    settings = f"{contest.path}/files/contest.yaml"
    contestants = f"{contest.path}/organise/contestants"
    organiser = crowd.organiser
    found: dict[str, Any] = {
        f"the organiser, {path}": organiser.caller.get(path)
        for path in (settings, contestants, boards)
    }
    for member in crowd.members:
        if member.username not in contest.contestants:
            continue
        caller = member.person().caller
        found[f"{member.username}, account"] = caller.get("/me")["user"]
        found[f"{member.username}, {boards}"] = caller.get(boards)
        for task in contest.tasks:
            path = f"{contest.task(task)}/submissions"
            listed = caller.get(path)
            found[f"{member.username}, {path}"] = listed
            for one in listed:
                files = caller.get(f"{path}/{one['number']}/files")
                for address in _addresses(files):
                    found[f"{member.username}, {address}"] = _hash(member, address)
    return found


def changed(before: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    return [
        f"{what}: was {str(before.get(what))[:300]}, is {str(now.get(what))[:300]}"
        for what in {**before, **now}
        if before.get(what) != now.get(what)
    ]


def _addresses(answer: Any) -> Iterator[str]:
    """Each file's address at the download door."""
    if isinstance(answer, dict):
        if "href" in answer:
            yield str(answer["href"])
        answer = [*answer.values()]
    if isinstance(answer, list):
        for each in answer:
            yield from _addresses(each)


def _hash(member: Member, address: str) -> str:
    got = httpx.get(stack.APP + address, cookies=member.cookies, timeout=120)
    assert got.is_success, f"{address}: {got.status_code}"
    assert got.content, f"{address} is empty"
    return hashlib.sha256(got.content).hexdigest()

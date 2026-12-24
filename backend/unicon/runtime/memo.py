"""Answers a process keeps for a few seconds, for a read that costs the git host
the same whoever asks. The first caller works the answer out and the ones
arriving meanwhile wait for it, so a burst of visitors costs the git host one
read. Only an answer that cannot change under its holder is kept, since
every caller is handed the same one. `forget` drops an answer this process
knows it has just made stale; another process's copy lasts its time.

Two more keep nothing by time: `together` shares one answer among those asking
at the same moment, and `shelf` holds what its caller checks before each use.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast
from weakref import WeakValueDictionary

from unicon.domain.clock import Clock
from unicon.domain.errors import PortError

MANY = 512
MOST_ON_SHELVES = 250_000
"""One entry is a submission's results as organisers read them on the
leaderboards, or as everyone else does, about 1.5 KB with its share of the
rows. So this is a contest of 500 contestants with 25 submissions to each of 10
tasks, in about 380 MB, and up to twice that where each contestant has made few.
A larger contest is kept whole too, alone, in as much more."""


@dataclass
class _Line:
    """Those waiting for one thing. `answers` holds the last one for each
    `given`, with the number of the run that gave it."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    runs: int = 0
    answers: list[tuple[object, int, Any]] = field(default_factory=list)

    def keep(self, given: object, answer: object) -> None:
        others = [each for each in self.answers if each[0] != given]
        self.answers = [*others, (given, self.runs, answer)]


@dataclass
class Memo:
    clock: Clock
    _kept: dict[str, tuple[datetime, Any]] = field(default_factory=dict)
    _working: dict[str, asyncio.Lock] = field(default_factory=dict)
    _forgotten: dict[str, int] = field(default_factory=dict)
    _lines: WeakValueDictionary[str, _Line] = field(default_factory=WeakValueDictionary)
    _shelves: dict[str, dict[Any, Any]] = field(default_factory=dict)

    async def remembered[T](
        self, name: str, keep: timedelta, work: Callable[[], Awaitable[T]]
    ) -> T:
        """The answer kept under `name`, or `work`'s, kept for `keep` from now.
        A caller arriving while `work` runs waits for its answer. An answer
        forgotten while `work` ran is handed to its callers and not kept,
        since it may have been read before the change that made it stale.
        """
        if self._fresh(name):
            return cast(T, self._kept[name][1])
        async with self._working.setdefault(name, asyncio.Lock()):
            if self._fresh(name):
                return cast(T, self._kept[name][1])
            began = self.forgotten(name)
            answer = await work()
            if self.forgotten(name) == began:
                self._kept[name] = (self.clock.now() + keep, answer)
            self._clear_stale()
            return answer

    async def together[T](self, name: str, given: object, work: Callable[[], Awaitable[T]]) -> T:
        """`work`'s answer, or that of another caller with an equal `given`
        whose `work` began after this one asked, so nobody is handed what was
        read before they came. One runs at a time under `name`, and the
        answers go once nobody waits. That the git host refused or did not
        answer is shared too, or each would wait for all those before it to
        find out; any other error is its caller's alone.
        """
        line = self._lines.setdefault(name, _Line())
        asked = line.runs
        async with line.lock:
            for of, run, answer in line.answers:
                if run > asked and of == given:
                    if isinstance(answer, PortError):
                        raise answer
                    return cast(T, answer)
            line.runs += 1
            try:
                made = await work()
            except PortError as exc:
                line.keep(given, exc)
                raise
            line.keep(given, made)
            return made

    def shelf(self, name: str) -> dict[Any, Any]:
        """The dict kept under `name`, for its caller to fill and to check. The
        one read longest ago goes first once they hold more than
        `MOST_ON_SHELVES` together, but never the one asked for.
        """
        shelf = self._shelves[name] = self._shelves.pop(name, {})
        while len(self._shelves) > 1 and sum(map(len, self._shelves.values())) > MOST_ON_SHELVES:
            del self._shelves[next(iter(self._shelves))]
        return shelf

    def forget(self, name: str) -> None:
        """Drop the answer kept under `name`, and any being worked out now."""
        self._kept.pop(name, None)
        self._forgotten[name] = self.forgotten(name) + 1

    def forgotten(self, name: str) -> int:
        """How many times `name` was forgotten."""
        return self._forgotten.get(name, 0)

    def _clear_stale(self) -> None:
        """Drop the answers past their time once there are many of them, so
        answers kept by name for each of many things, each publication,
        do not pile up for as long as the process runs.
        """
        if len(self._kept) < MANY:
            return
        now = self.clock.now()
        for name in [name for name, (until, _) in self._kept.items() if until <= now]:
            del self._kept[name]
            working = self._working.get(name)
            if working is not None and not working.locked():
                del self._working[name]

    def _fresh(self, name: str) -> bool:
        kept = self._kept.get(name)
        return kept is not None and self.clock.now() < kept[0]

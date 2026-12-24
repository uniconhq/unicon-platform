"""Runs many contests and cases side by side and gathers what went another way
than expected."""

from __future__ import annotations

import json
import time
import traceback
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tests.examples import limits, read
from tests.examples.one_case import Group
from tests.examples.people import People
from tests.examples.play import Play, Site
from tests.examples.read import Case, Contest

SMALL = {"bayside-beginner-112": 10}
"""The contests every change is tried on, and the speed that ends each in ten
minutes: its submissions are too few to need its own."""
SMALL_CASES = {
    "languages": (
        "C, compile error",
        "C++, too much memory",
        "Java, right",
        "Kotlin, wrong",
        "Python, too much memory",
        "Notebook, right",
        "JavaScript, crashes",
        "TypeScript, wrong",
        "C#, right",
        "Rust, slow",
        "R, right",
        "Ruby, compile error",
    ),
    "connections": (
        "A value of each type reaches a step",
        "A file, where a called workflow takes a folder",
        "One workflow called twice, and a newer version beside it",
        "Two players, a judge who stops them, and a step that reads how they ended",
        "A check for the submission, for each subtask and for each test",
    ),
    "odd-input": (
        "An empty program",
        "A name with an emoji, a space and Chinese",
        "Windows line endings in a test and its answer",
        "The right answer followed by bytes that are not text",
    ),
    "refused-connections": (
        "Text where a number is taken",
        "A step reading itself",
        "Two workflows that use each other",
        "A contestant setting a limit",
        "A program that calls out to the internet",
    ),
}
PEOPLE_APART = 3
"""How far into the list of people each contest's begin after the last one's."""


@dataclass
class Result:
    name: str
    kind: str
    wrong: list[str] = field(default_factory=list)
    unsettled: list[str] = field(default_factory=list)
    submissions: int = 0
    refused: int = 0
    looks: int = 0
    seconds: float = 0
    waited: float = 0

    @property
    def right(self) -> bool:
        return not self.wrong and not self.unsettled

    def __str__(self) -> str:
        said = f"{self.kind} {self.name}: {'right' if self.right else 'WRONG'}"
        if self.kind == "contest":
            said += (
                f", {self.submissions} submissions, {self.refused} rightly refused, "
                f"{self.looks} looks, the longest wait for one {self.waited:.0f} s"
            )
        late = [f"{each}: not graded before the next event" for each in self.unsettled]
        return "\n    ".join([f"{said}, {self.seconds:.0f} s", *self.wrong, *late])


class Runs:
    def __init__(
        self,
        contests: list[Contest],
        cases: list[Case],
        *,
        said: Callable[[str], None] = print,
    ) -> None:
        self._contests = contests
        self._cases = cases
        self._said = said
        self._people = People(needed(contests))
        self._site = Site(self._people)
        self._groups: dict[str, Group] = {}
        for case in cases:
            if case.group not in self._groups:
                alike = [each for each in cases if each.group == case.group]
                self._groups[case.group] = Group(self._site, alike)

    def all(self, at_once: int, cases_at_once: int) -> list[Result]:
        """A case that cuts the server off from a site runs after the rest."""
        alone = [case for case in self._cases if cuts_off(case)]
        together = [case for case in self._cases if not cuts_off(case)]
        with (
            ThreadPoolExecutor(at_once) as some,
            ThreadPoolExecutor(cases_at_once) as more,
        ):
            contests = [
                some.submit(self._timed, self._contest, n, each)
                for n, each in enumerate(self._contests)
            ]
            tried = [
                more.submit(self._timed, self._case, n, each)
                for n, each in enumerate(together)
            ]
            results = [each.result() for each in [*contests, *tried]]
        results += [self._timed(self._case, n, each) for n, each in enumerate(alone)]
        return results

    def _timed(self, does: Callable[[int, Any], Result], n: int, each: Any) -> Result:
        began = time.time()
        try:
            result = does(n, each)
        except Exception:  # noqa: BLE001  the others go on
            kind = "contest" if isinstance(each, Contest) else "case"
            result = Result(name_of(each), kind, [traceback.format_exc()])
        result.seconds = time.time() - began
        self._said(str(result))
        return result

    def _contest(self, n: int, contest: Contest) -> Result:
        played = Play(self._site, contest, n * PEOPLE_APART).run()
        return Result(
            contest.name,
            "contest",
            played.wrong,
            played.unsettled,
            played.submissions,
            played.refused,
            played.looks,
            waited=played.waited,
        )

    def _case(self, n: int, case: Case) -> Result:
        people = self._people.of("")
        wrong = self._groups[case.group].differs(case, people[n % len(people)])
        return Result(name_of(case), "case", wrong)


def name_of(each: Contest | Case) -> str:
    return each.name if isinstance(each, Contest) else f"{each.group}: {each.name}"


def cuts_off(case: Case) -> bool:
    return any("blocked" in each for each in case.given.get("saves") or [])


def needed(contests: Iterable[Contest]) -> dict[str, int]:
    """The most people of each address any one contest has."""
    most = {"": 6}
    for contest in contests:
        mine: dict[str, int] = {}
        for index, contestant in enumerate(contest.contestants):
            address = contest.way(index)[2]
            mine[address] = mine.get(address, 0) + contestant.size
        most |= {each: max(n, most.get(each, 0)) for each, n in mine.items()}
    return most


def chosen(names: list[str]) -> tuple[list[Contest], list[Case]]:
    """Every contest and case, or those named: a contest, a group of cases, or
    a group and part of a case's name as `languages: Kotlin`."""
    limits.build()
    contests, cases = read.contests(), list(read.cases())
    if not names:
        return contests, cases
    found = [each for each in contests if each.name in names]
    tried = [
        each
        for each in cases
        if any(each.group == n or (":" in n and n in name_of(each)) for n in names)
    ]
    missing = (
        set(names) - {each.name for each in found} - {each.group for each in tried}
    )
    if unknown := [n for n in missing if not any(n in name_of(each) for each in tried)]:
        raise ValueError(
            f"no contest, group or case named {', '.join(sorted(unknown))}"
        )
    return found, tried


def small() -> tuple[list[Contest], list[Case]]:
    contests = [each for each in read.contests() if each.name in SMALL]
    for each in contests:
        each.speed = SMALL[each.name]
    cases = [
        each for each in read.cases() if each.name in SMALL_CASES.get(each.group, ())
    ]
    return contests, cases


def write_report(results: list[Result], path: Path) -> None:
    path.write_text(json.dumps([asdict(each) for each in results], indent=2) + "\n")

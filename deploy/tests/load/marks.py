"""What each run must reach, written down before the first."""

from __future__ import annotations

from dataclasses import dataclass

PAGE_SECONDS = 2.0
"""99 in 100 pages open within it, and every read of a leaderboard is."""
SUBMIT_SECONDS = 5.0
"""99 in 100 submits are answered within it. Proposed: nobody watching the clock
should wonder whether it went through."""
QUIET_SECONDS = 15.0
"""From a submit on a quiet site to its result."""
SIGN_IN_SECONDS = 5.0
"""The longest a page of a sign-in keeps one of 40 people waiting."""
CONNECTIONS = 90
"""Of the 100 Postgres allows, over both databases. Proposed: the rest is left for
an operator."""


@dataclass(frozen=True)
class Mark:
    what: str
    most: float
    found: float
    unit: str = ""

    @property
    def reached(self) -> bool:
        return self.found <= self.most

    def __str__(self) -> str:
        said = "passes" if self.reached else "FAILS"
        return f"{said}: {self.what}: {self.found:g}{self.unit}, at most {self.most:g}"


def told(marks: list[Mark]) -> bool:
    """Prints each, and says whether all are reached."""
    print("", *marks, sep="\n", flush=True)
    return all(each.reached for each in marks)

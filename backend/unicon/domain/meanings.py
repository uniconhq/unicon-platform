"""What a page names each reported value by, and what its number means."""

from dataclasses import dataclass
from decimal import Decimal

from unicon.domain.blocks.numbers import Better


@dataclass(frozen=True, slots=True)
class ReportMeaning:
    """One report of a run workflow as a page names it and what its number
    means. Which way is better and its bounds come only from the
    `primitive.yaml` or `program.yaml` that made the number, and nothing
    after it restates them. `made_by` names that file: `unicon/exec`, or
    `diff/program.yaml`.
    """

    name: str
    made_by: str
    title: str | None = None
    unit: str | None = None
    better: Better | None = None
    at_least: int | Decimal | None = None
    at_most: int | Decimal | None = None

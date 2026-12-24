"""Resolve a language to immutable public package pieces for both machines."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from unicon.domain.environment import CondaPiece


class RegistryPort(Protocol):
    async def solve(
        self,
        language: str,
        specs: Sequence[str],
        newest_before: datetime | None,
        cuda: int | None,
    ) -> dict[str, list[CondaPiece]]: ...

    async def python_packages(self, piece: CondaPiece) -> dict[str, str]:
        """The version of each Python package `piece` installs, by its PyPI
        name, without downloading it."""
        ...

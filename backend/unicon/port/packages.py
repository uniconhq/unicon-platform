"""Resolve checked requirements outside a request, retaining files until stored."""

from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from unicon.domain.environment import Asked, EnvironmentLock

Missing = Callable[[Mapping[str, int]], Awaitable[set[str]]]
"""Which of these pieces, each a digest with its size, are not stored yet."""


@dataclass(frozen=True, slots=True)
class PreparedEnvironment:
    """`files` holds each piece of `lock` that is not stored yet, by digest,
    and may hold others."""

    lock: EnvironmentLock
    files: dict[str, Path]


class PackageResolver(Protocol):
    def prepare(
        self,
        asked: Asked,
        *,
        cap: int,
        missing: Missing,
        previous: EnvironmentLock | None = None,
        proceed: Callable[[], Awaitable[None]] | None = None,
        cuda: int | None,
    ) -> AbstractAsyncContextManager[PreparedEnvironment]:
        """Resolve each set `asked` asks for, for the CUDA major `cuda` when
        one is given, and download what `missing` says is not stored yet,
        awaiting `proceed` before each language and each piece downloaded; it
        raises to stop the work.
        """
        ...

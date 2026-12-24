"""A file's bytes going into the verified large-file store of their place.

A contestant's bytes go through the proxy directly to the host, which checks
that the person may write to the place, hashes the body as it stores it,
refuses anything that is not the size and digest the address names, and
records that the object belongs to the place.

Any host behind this port must therefore offer: an address a client sends one
object's bytes to, which names the object by digest and length and is refused
unless the caller may write to the place; a check that the stored bytes are
the ones named, made by the host and not by the client; and a way to ask
whether a place holds an object.
"""

from collections.abc import AsyncIterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from unicon.domain.identity import Identity
from unicon.domain.ids import TaskId, WorkflowId, WorkspaceId
from unicon.domain.uploads import Door


@dataclass(frozen=True, slots=True)
class SubmissionPlace:
    """Where one contestant's submissions to one task are kept."""

    workspace: WorkspaceId
    task: TaskId


@dataclass(frozen=True, slots=True)
class TaskPlace:
    """A task itself, which its organisers write."""

    task: TaskId


@dataclass(frozen=True, slots=True)
class WorkflowPlace:
    """A workflow itself, which its owner writes."""

    workflow: WorkflowId


@dataclass(frozen=True, slots=True)
class PackagePlace:
    """The platform's shared, content-addressed package store."""


UploadPlace = SubmissionPlace | TaskPlace | WorkflowPlace | PackagePlace


class UploadPort(Protocol):
    def door(self, place: UploadPlace, *, as_: Identity, digest: str, size: int) -> Door:
        """Where the bytes of one object go in the place's large-file store,
        and what to present there as `as_`. Nothing is called and nothing is
        written: this is the address, worked out from the place and the
        object, for the proxy to send a body to.
        """
        ...

    async def holds(self, place: UploadPlace, *, as_: Identity, digest: str, size: int) -> bool:
        """Whether the place's large-file store holds that object, asked as
        `as_`. False when it does not; `NotFound` when there is no such
        place.
        """
        ...

    async def missing(
        self, place: UploadPlace, *, as_: Identity, objects: Mapping[str, int]
    ) -> set[str]:
        """The digests of `objects`, each with its size, that the place's
        large-file store does not hold at that size.
        """
        ...

    async def names_packages(self, pieces: Mapping[str, int]) -> bool:
        """Whether a commit in the package store points at exactly these
        pieces.
        """
        ...

    async def name_packages(self, pieces: Mapping[str, int]) -> None:
        """Have a commit in the package store point at these pieces, each a
        digest with its size. The host removes a stored object no commit
        points at once it is a week old. Naming the same pieces again changes
        nothing.
        """
        ...

    async def store(
        self,
        place: UploadPlace,
        *,
        as_: Identity,
        digest: str,
        size: int,
        content: AsyncIterable[bytes],
    ) -> None:
        """Stream a completed organiser upload into the same verified LFS door."""
        ...

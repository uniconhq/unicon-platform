"""The git host's large-file store in memory. A test plays the browser through
`send`, handing back the address the door gave out.

It refuses what Forgejo refuses, measured on the dev stack: a body that does
not hash to the digest in the address, and a body whose length is not the one
in the address.

It is also **as lax as Forgejo where that matters**. A second send of an
object the store already holds is taken at whatever length its address
claims, without the body being read, which is the behaviour that makes
`holds` have to measure rather than ask whether a pair is registered; a fake
that were stricter here would hide the one mistake this store can lead the
platform into. `holds` answers on the object's real length, as the batch
endpoint does.

A repository that is not there is `NotFound`, and one the person has no
access to is `Forbidden`, also to a question about its files (measured on
Forgejo 17.0.1).

What it does not model is that the real one takes any well-formed address from
anyone who may write there: here an address nobody was given is refused.
"""

import base64
import hashlib
from collections.abc import AsyncIterable, Callable, Mapping
from dataclasses import dataclass, field
from typing import override

from unicon.adapters.git_host.fake.state import Repo, State
from unicon.adapters.ids import location, parse_task, parse_workspace
from unicon.domain.errors import Forbidden, Rejected
from unicon.domain.identity import AsUser, Identity, Platform
from unicon.domain.uploads import Door, read_pointer
from unicon.port.uploads import (
    PackagePlace,
    SubmissionPlace,
    TaskPlace,
    UploadPlace,
    UploadPort,
    WorkflowPlace,
)


def repo_of(place: UploadPlace) -> str:
    return _repo_of(place)


def _repo_of(place: UploadPlace) -> str:
    match place:
        case PackagePlace():
            return "unicon/packages"
        case WorkflowPlace(workflow=workflow):
            owner, name = workflow.split("/")
            return f"{owner}/{name}.workflow"
        case SubmissionPlace(workspace=workspace, task=task):
            return f"{workspace}::{task}"
        case TaskPlace(task=task):
            return f"{task}"
    raise Rejected(f"no repository for {place!r}")


def _location(place: UploadPlace) -> tuple[str, str]:
    match place:
        case SubmissionPlace(workspace=workspace, task=task):
            ref = parse_workspace(workspace)
            return ref.org, ref.submission_repo(parse_task(task).task)
        case TaskPlace(task=task):
            return location(task)
        case _:
            owner, _, name = _repo_of(place).partition("/")
            return owner, name


@dataclass(frozen=True, slots=True)
class _Address:
    place: UploadPlace
    as_: Identity
    repo: str
    digest: str
    size: int
    authorization: str


@dataclass
class FakeUploads(UploadPort):
    """The objects each repository holds, by (digest, size), with the bytes,
    so a pointer can be resolved the way Forgejo's media endpoint resolves
    one.
    """

    state: State
    held: dict[str, dict[tuple[str, int], bytes]] = field(default_factory=dict)
    _addresses: dict[str, _Address] = field(default_factory=dict)
    lfs: dict[str, bytes] = field(default_factory=dict)
    named: set[frozenset[str]] = field(default_factory=set)
    """The package pieces a commit points at, by the lock that names them."""

    def door(self, place: UploadPlace, *, as_: Identity, digest: str, size: int) -> Door:
        repo = _repo_of(place)
        path = f"/{repo}.git/info/lfs/objects/{digest}/{size}"
        authorization = (
            "Basic platform"
            if isinstance(place, PackagePlace) and isinstance(as_, Platform)
            else _basic(as_)
        )
        self._addresses[path] = _Address(place, as_, repo, digest, size, authorization)
        return Door(path=path, authorization=authorization)

    async def store(
        self,
        place: UploadPlace,
        *,
        as_: Identity,
        digest: str,
        size: int,
        content: AsyncIterable[bytes],
    ) -> None:
        door = self.door(place, as_=as_, digest=digest, size=size)
        body = bytearray()
        async for chunk in content:
            body.extend(chunk)
        self.send(door.path, door.authorization, bytes(body))

    @override
    async def holds(self, place: UploadPlace, *, as_: Identity, digest: str, size: int) -> bool:
        """Whether the place holds that object at that length, measured
        rather than looked up, so a pair registered at a length the object
        never had answers no.
        """
        return not await self.missing(place, as_=as_, objects={digest: size})

    @override
    async def missing(
        self, place: UploadPlace, *, as_: Identity, objects: Mapping[str, int]
    ) -> set[str]:
        self._require(place, as_, self.state.may_read)
        held = {digest: self._content(_repo_of(place), digest) for digest in objects}
        return {
            digest
            for digest, content in held.items()
            if content is None or len(content) != objects[digest]
        }

    @override
    async def names_packages(self, pieces: Mapping[str, int]) -> bool:
        return frozenset(pieces) in self.named

    @override
    async def name_packages(self, pieces: Mapping[str, int]) -> None:
        self.named.add(frozenset(pieces))

    def _require(self, place: UploadPlace, as_: Identity, may: Callable[[int, Repo], bool]) -> None:
        """The packages have no repository here, and the platform reaches all."""
        if isinstance(place, PackagePlace):
            return
        repo = self.state.repo(*_location(place))
        user_id = self.state.author(as_)
        if user_id is not None and not may(user_id, repo):
            raise Forbidden("Unauthorized")

    def _content(self, repo: str, digest: str) -> bytes | None:
        for (held, _), content in self.held.get(repo, {}).items():
            if held == digest:
                return content
        return None

    def resolve(self, repo: str, content: bytes) -> bytes:
        """What a read of `content` gives back: the object's bytes when it is
        a pointer this repository holds, and the content itself otherwise.
        Forgejo's media endpoint does exactly this (measured), and a pointer
        to an object the repository does not hold reads back as the pointer.
        """
        named = read_pointer(content)
        if named is None:
            return content
        held = self._content(repo, named[0])
        return held if held is not None else content

    def send(self, path: str, authorization: str, body: bytes) -> None:
        """What the proxy does with the browser's body once the door let it
        through. `Forbidden` for an address nobody was given or a credential
        that is not the one it came with; `Rejected` for a body that is not
        what the address names, and then nothing is kept.

        An object the place already holds is linked at the length the address
        claims without the body being read at all, which is what the real one
        does and what `holds` is written not to trust.
        """
        address = self._addresses.get(path)
        if address is None or address.authorization != authorization:
            raise Forbidden("no such address")
        self._require(address.place, address.as_, self.state.may_write)
        kept = self.held.setdefault(address.repo, {})
        if address.digest in {digest for digest, _ in kept}:
            kept[(address.digest, address.size)] = next(
                content for (digest, _), content in kept.items() if digest == address.digest
            )
            return
        if len(body) != address.size:
            raise Rejected("content size does not match")
        if hashlib.sha256(body).hexdigest() != address.digest:
            raise Rejected("content hash does not match OID")
        kept[(address.digest, address.size)] = body
        self.lfs[address.digest] = body

    def put(self, place: UploadPlace, content: bytes) -> tuple[str, int]:
        """Put an object into a place without going through a door, for a
        test that is not about the door. Returns its digest and size.
        """
        digest, size = hashlib.sha256(content).hexdigest(), len(content)
        self.held.setdefault(_repo_of(place), {})[(digest, size)] = content
        self.lfs[digest] = content
        return digest, size

    def forget(self, place: UploadPlace, digest: str, size: int) -> None:
        """Drop an object the way the git host's collector would."""
        self.held.get(_repo_of(place), {}).pop((digest, size), None)

    def forget_place(self, place: UploadPlace) -> None:
        """Every object of a place whose repository is deleted."""
        self.held.pop(_repo_of(place), None)

    def clean_packages(self) -> None:
        """Drop every package piece no commit points at, as Forgejo's nightly
        cleanup does once a piece is a week old.
        """
        held = self.held.get(_repo_of(PackagePlace()), {})
        for digest, size in held.keys() - {
            piece for piece in held if any(piece[0] in named for named in self.named)
        }:
            del held[(digest, size)]


def _basic(as_: Identity) -> str:
    match as_:
        case AsUser(credential=credential):
            return "Basic " + base64.b64encode(f":{credential.access}".encode()).decode()
        case _:
            raise Forbidden("only a person uploads a file")

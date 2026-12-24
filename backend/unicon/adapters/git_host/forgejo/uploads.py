"""Forgejo's large-file store as the upload port: the address a browser's
bytes go to, and the check that they arrived.

Forgejo runs a git-lfs server on every repository. An object is sent with
`PUT /<owner>/<repo>.git/info/lfs/objects/<oid>/<size>`, which needs write
access to that repository, hashes the body as it streams it into the bucket,
refuses it with 422 when the hash or the length is not the one the address
names, and records that the object belongs to the repository. No earlier
call is needed; the PUT alone does all of it.

**The credential is Basic, not Bearer.** Forgejo's LFS routes read
`Bearer` only as their own internal token, so the access token the platform
holds for a person reaches them in the password half of a Basic header
instead. Forgejo's basic verifier tries the password as an OAuth2 access
token before anything else, and the user half is ignored once it does, so
the header carries no name (measured 2026-10-03). The platform uses its
service account API token in the same Basic form for the shared package store
(measured 2026-11-01).

**`holds` asks the batch endpoint, not `verify`.** This is the one that
matters. Once a caller can reach an object at all, `verify` answers 200 for
any length they claim, and so does a second PUT, so neither proves what the
platform has to know before it writes a pointer: that this place holds
*this* object at *this* length. The batch endpoint measures the stored
object and answers an error naming its real length when the claim is wrong.
Without it, someone who had legitimately uploaded one large file could claim
it again at any size they liked, and every pointer the platform then wrote
would name a length that was not the file's (measured).

Two more things this adapter is careful about. The address is built here and
nowhere else, from the place and the object, so no part of a browser's
request decides where its bytes land. And `holds` asks as the person,
because an object's bytes being in the store is not the same as this
repository being allowed it: the question is whether a commit here may point
at it.

**Forgejo's nightly `gc_lfs` removes an object once it is a week old and its
repository holds no pointer to it.** A file of a task, a workflow or a
submission is committed as a pointer when it is saved. No commit is made for
the packages a lock names, so each lock gets a branch of its own holding one
pointer file per piece: two saves at once never write the same branch, and
deleting the branch gives its pieces up.
"""

import base64
import hashlib
from collections.abc import AsyncIterable, Collection, Mapping
from typing import Any

from unicon.adapters.forgejo_http import Http
from unicon.adapters.http import json_of, segment
from unicon.adapters.ids import MalformedId, parse_task, parse_workflow, parse_workspace
from unicon.domain.errors import Forbidden, NotFound, PortError, Unavailable
from unicon.domain.identity import PLATFORM, AsUser, Identity, Platform
from unicon.domain.uploads import Door, pointer_text
from unicon.port.uploads import PackagePlace, SubmissionPlace, TaskPlace, UploadPlace, WorkflowPlace

LFS_MEDIA_TYPE = "application/vnd.git-lfs+json"
PACKAGES = "/api/v1/repos/unicon/packages"


class ForgejoUploads:
    def __init__(self, http: Http, platform_token: str = "", *, bulk: Http | None = None) -> None:
        self._http = http
        self._bulk = bulk or http
        self._platform_token = platform_token

    def door(self, place: UploadPlace, *, as_: Identity, digest: str, size: int) -> Door:
        owner, name = _repo_of(place)
        return Door(
            path=f"/{segment(owner)}/{segment(name)}.git/info/lfs/objects/{digest}/{size}",
            authorization=self._authorization(as_),
        )

    def _authorization(self, as_: Identity) -> str:
        if isinstance(as_, Platform) and self._platform_token:
            return "Basic " + base64.b64encode(f":{self._platform_token}".encode()).decode()
        return _basic(as_)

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
        await self._bulk.put_stream(
            door.path,
            content,
            headers={
                "Authorization": door.authorization,
                "Content-Length": str(size),
                "Content-Type": "application/octet-stream",
            },
        )

    async def holds(self, place: UploadPlace, *, as_: Identity, digest: str, size: int) -> bool:
        return not await self.missing(place, as_=as_, objects={digest: size})

    async def missing(
        self, place: UploadPlace, *, as_: Identity, objects: Mapping[str, int]
    ) -> set[str]:
        if not objects:
            # Forgejo answers `null` here.
            return set()
        owner, name = _repo_of(place)
        answered = json_of(
            await self._http.request(
                "POST",
                f"/{segment(owner)}/{segment(name)}.git/info/lfs/objects/batch",
                json={
                    "operation": "download",
                    "transfers": ["basic"],
                    "objects": [{"oid": oid, "size": size} for oid, size in objects.items()],
                },
                headers={
                    "Authorization": self._authorization(as_),
                    "Accept": LFS_MEDIA_TYPE,
                    "Content-Type": LFS_MEDIA_TYPE,
                },
            )
        )
        return _missing(answered, objects.keys())

    async def names_packages(self, pieces: Mapping[str, int]) -> bool:
        try:
            await self._http.call(PLATFORM, "GET", f"{PACKAGES}/branches/{_branch_of(pieces)}")
        except NotFound:
            return False
        return True

    async def name_packages(self, pieces: Mapping[str, int]) -> None:
        if await self.names_packages(pieces):
            return
        try:
            await self._bulk.call(
                PLATFORM,
                "POST",
                f"{PACKAGES}/contents",
                json={
                    "new_branch": _branch_of(pieces),
                    "message": "Name the packages of a lock",
                    "files": [
                        {
                            "operation": "create",
                            "path": digest,
                            "content": base64.b64encode(pointer_text(digest, size)).decode(),
                        }
                        for digest, size in sorted(pieces.items())
                    ],
                },
            )
        except PortError:
            # Another save may have named the same pieces at the same moment.
            if not await self.names_packages(pieces):
                raise


def _branch_of(pieces: Mapping[str, int]) -> str:
    return f"lock-{hashlib.sha256(''.join(sorted(pieces)).encode()).hexdigest()}"


def _missing(answered: dict[str, Any], asked: Collection[str]) -> set[str]:
    """The objects the batch answer gives an error of their own: 404 where
    the place does not hold it, 422 where it holds it at another length. An
    answer about anything but the objects asked about is the host behaving
    unlike itself, which is not a no and must not be read as one.
    """
    objects = answered.get("objects")
    if not isinstance(objects, list) or not all(isinstance(each, dict) for each in objects):
        raise Unavailable("the large-file store answered about no object")
    if sorted(str(each.get("oid")) for each in objects) != sorted(asked):
        raise Unavailable("the large-file store answered about another object")
    return {each["oid"] for each in objects if each.get("error") is not None}


def _repo_of(place: UploadPlace) -> tuple[str, str]:
    """The owner and name of the repository an upload's bytes belong to."""
    match place:
        case PackagePlace():
            return ("unicon", "packages")
        case WorkflowPlace(workflow=workflow):
            ref = parse_workflow(workflow)
            return ref.owner, ref.repo
        case SubmissionPlace(workspace=workspace, task=task):
            workspace_ref = parse_workspace(workspace)
            return workspace_ref.org, workspace_ref.submission_repo(parse_task(task).task)
        case TaskPlace(task=task):
            task_ref = parse_task(task)
            return task_ref.org, task_ref.repo
    raise MalformedId(f"no repository for {place!r}")


def _basic(as_: Identity) -> str:
    """The person's access token in the password half of a Basic header,
    which is the only form Forgejo's large-file routes take.
    """
    match as_:
        case AsUser(credential=credential):
            return "Basic " + base64.b64encode(f":{credential.access}".encode()).decode()
        case _:
            raise Forbidden("only a person uploads a file")

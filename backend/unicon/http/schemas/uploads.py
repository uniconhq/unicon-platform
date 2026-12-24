"""What the upload routes take and answer with. A file goes from the browser
straight into Forgejo's large-file store through the upload door.
"""

import uuid

from pydantic import BaseModel, Field

from unicon.domain.uploads import UploadStatus
from unicon.services.uploads import Slot


class UploadRequest(BaseModel):
    """One file to upload for the task's contestant input `input`: where it
    goes under the input, one name for a file input and a path of names for
    a folder input.

    The digest is what Forgejo checks the bytes against as they arrive, so
    a file that changed between being read and being sent is refused there
    rather than committed.
    """

    input: str
    filename: str
    size: int
    sha256: str
    content_type: str | None = None
    part: int | None = Field(default=None, ge=1)


UploadSlot = Slot
"""A slot, the services' own record."""


class Upload(BaseModel):
    """Where one upload stands: the input it is for, empty for a file an
    organiser puts into the task. `verified` is an upload a submit or a save
    may name.
    """

    id: uuid.UUID
    input: str
    filename: str
    content_type: str | None
    size: int
    sha256: str
    status: UploadStatus


class PartUploadRequest(BaseModel):
    """A resumable organiser upload, bounded again by the deployment's cap."""

    path: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SignParts(BaseModel):
    numbers: list[int] = Field(min_length=1, max_length=1000)


class FinishedPart(BaseModel):
    number: int = Field(ge=1, le=10000)
    etag: str = Field(min_length=1, max_length=1024)


class FinishParts(BaseModel):
    parts: list[FinishedPart] = Field(min_length=1, max_length=10000)

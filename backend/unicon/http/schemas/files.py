"""What the file routes take and answer with. A file's content travels as
text: as it is when its bytes are UTF-8, and in base64 when they are not, so
a binary file makes the same round trip as a text one.
"""

import base64
import binascii
import uuid
from typing import Any, Literal, Self

from pydantic import BaseModel, model_validator

from unicon.domain.content import ConflictToken, EntryKind, Uploaded, UploadInfo
from unicon.domain.content import File as FileRecord
from unicon.domain.content import TreeEntry as TreeEntryRecord
from unicon.domain.submissions import Option
from unicon.http.schemas.exact import Values
from unicon.services.form_values import Blocker, EntryDefaults, FormValues

Encoding = Literal["utf-8", "base64"]


def _decoded(encoding: Encoding, content: str) -> bytes:
    if encoding == "base64":
        try:
            return base64.b64decode(content, validate=True)
        except binascii.Error as exc:
            raise ValueError("The content is not valid base64.") from exc
    return content.encode("utf-8")


class Encoded(BaseModel):
    """File content as text, which must decode as its `encoding` says."""

    encoding: Encoding = "utf-8"
    content: str

    @model_validator(mode="after")
    def _decodes(self) -> Self:
        self.data()
        return self

    def data(self) -> bytes:
        return _decoded(self.encoding, self.content)


def written_content(
    encoding: Encoding, content: str | None, upload: uuid.UUID | None
) -> bytes | Uploaded:
    """`ValueError` unless exactly one of `content` and `upload` is given,
    or for content that does not decode as its `encoding` says.
    """
    if (content is None) == (upload is None):
        raise ValueError("Give the content or an upload, one of the two.")
    if upload is not None:
        return Uploaded(upload)
    assert content is not None
    return _decoded(encoding, content)


def token_of(value: str | None) -> ConflictToken | None:
    return ConflictToken(value) if value is not None else None


class FileContent(BaseModel):
    """One file at one version, with the token a write presents back. For a
    file an organiser uploaded, `content` is the pointer to the bytes, never
    opened as text, and `upload` the size and SHA-256 of what it holds.
    `version` is null when Forgejo names no commit and it was not read at
    one. `href` is where the download door serves it: a task's file at
    `version`, a workflow draft's as last saved; null for a contest's file
    and a task's without a version.
    """

    path: str
    encoding: Encoding
    content: str
    token: str
    upload: UploadInfo | None
    version: str | None
    href: str | None

    @classmethod
    def of(cls, file: FileRecord, href: str | None) -> FileContent:
        encoding: Encoding
        try:
            encoding, content = "utf-8", file.content.decode("utf-8")
        except UnicodeDecodeError:
            encoding, content = "base64", base64.b64encode(file.content).decode("ascii")
        return cls(
            path=file.path,
            encoding=encoding,
            content=content,
            token=str(file.token),
            upload=file.upload,
            version=file.version,
            href=href,
        )


class TreeEntry(BaseModel):
    """One entry of a folder, with `href` as `FileContent` says; null for a
    folder. `unicon` marks a file or folder Unicon writes itself, which is
    read but never changed or removed.
    """

    path: str
    kind: EntryKind
    size: int | None
    upload: UploadInfo | None
    version: str | None
    token: str | None
    start: str | None
    unicon: bool
    href: str | None

    @classmethod
    def of(cls, entry: TreeEntryRecord, href: str | None) -> TreeEntry:
        return cls(
            path=entry.path,
            kind=entry.kind,
            size=entry.size,
            upload=entry.upload,
            version=entry.version,
            token=entry.token,
            start=entry.start,
            unicon=entry.unicon,
            href=href if entry.kind is EntryKind.FILE else None,
        )


class WriteFile(Encoded):
    """One file of a contest written, `token` being the one it was read with
    or null for a new file, and `confirm` and `asked` answering the question
    a running contest asks first.
    """

    token: str | None
    message: str | None = None
    confirm: bool = False
    asked: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_upload(cls, given: Any) -> Any:
        # An upload named beside the content is refused rather than dropped.
        if isinstance(given, dict) and "upload" in given:
            raise ValueError("A contest's file cannot be an upload.")
        return given


class RollbackFile(BaseModel):
    """Write a contest's file as it was at `version` back as a new change,
    `token` being the one of the file as it is now, and `confirm` and
    `asked` doing what they do for a write.
    """

    version: str
    token: str | None
    message: str | None = None
    confirm: bool = False
    asked: str | None = None


class Written(BaseModel):
    """A contest's file written: the version the change made, and, for
    `contest.yaml`, each leaderboard's `notes` on the tasks it covers, such
    as one that counts nothing from a task.
    """

    version: str
    notes: list[str]


class Settings(BaseModel):
    """A contest's settings as their form reads them: `contest.yaml`'s data
    as plain values, its leaderboards and their columns as lists of named
    entries. When the file does not read as settings, `values` is null and
    `unreadable` says why; a file not there yet has empty values and no
    token. `machines` are the choices of where the contest's gradings run,
    and `pool` the one it grades on now. `opening` is what still keeps a
    draft or archived contest from opening, each as the save that opens it
    would be refused, empty once it is open; and `defaults` what a contest's ways in
    are where its settings say nothing.
    """

    values: Values | None
    unreadable: str | None
    token: str | None
    version: str | None
    machines: list[Option]
    pool: str
    formulas: dict[str, dict[str, str]]
    opening: list[Blocker]
    defaults: EntryDefaults

    @classmethod
    def of(cls, found: FormValues) -> Settings:
        return cls(
            values=found.values,
            unreadable=found.unreadable,
            token=str(found.token) if found.token is not None else None,
            version=found.version,
            machines=list(found.machines),
            pool=found.pool,
            formulas={key: dict(columns) for key, columns in found.formulas.items()},
            opening=list(found.opening),
            defaults=found.defaults,
        )


class WriteSettings(BaseModel):
    """A contest's settings saved from its form: every value, as `Settings`
    gives them, written into `contest.yaml` as it is.
    """

    values: Values
    token: str | None
    confirm: bool = False
    asked: str | None = None

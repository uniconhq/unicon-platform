"""Files, versions and history as the port hands them out, and the rules a
path a person names must pass. Two files with the same content carry the same
`ConflictToken`, so a comparison tells a changed file without reading either.
"""

import hashlib
import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

from unicon.domain.errors import InvalidPath
from unicon.domain.ids import VersionId

Files = dict[str, bytes]

UNSAFE_CHARACTERS = frozenset('\\?#%:*"<>|[')
"""Characters a URL or git reads as something else: `[` starts a range in
the patterns a step's checkout fetches by, as `!` does a negation at a
path's start."""


NAME_MAX = 255
"""The bytes Linux takes in one file's or folder's name, counted in UTF-8."""


def long_name_problem(name: str) -> str | None:
    size = len(name.encode(errors="surrogatepass"))
    if size <= NAME_MAX:
        return None
    return (
        f"This file name is too long: it takes {size} bytes, and the most is {NAME_MAX}. "
        "A letter such as é takes 2 bytes, and one such as 語 takes 3. Give a shorter name."
    )


def check_path(path: str) -> str:
    """`path` when it is a plain relative path, and `InvalidPath` otherwise."""
    segments = path.split("/")
    if (
        not path
        or path.startswith("!")
        or any(segment in ("", ".", "..") for segment in segments)
        or any(character in UNSAFE_CHARACTERS or ord(character) < 32 for character in path)
    ):
        raise InvalidPath(
            f"{path!r} cannot be used as a file's path. Give a path inside the task or "
            "contest, with no empty, . or .. parts.",
            path=path,
        )
    return path


CI_FOLDERS = frozenset({".forgejo", ".gitea", ".github"})
"""The folders Forgejo reads workflows from, which Unicon alone writes."""


def in_ci_folder(path: str) -> bool:
    return path.split("/", 1)[0] in CI_FOLDERS


def check_written_path(path: str) -> str:
    if in_ci_folder(check_path(path)):
        raise InvalidPath(
            f"{path!r} cannot be written: Unicon keeps the folders "
            f"{', '.join(sorted(CI_FOLDERS))} for itself.",
            path=path,
        )
    for part in path.split("/"):
        if problem := long_name_problem(part):
            raise InvalidPath(problem, path=path)
    return path


_EXAMPLES = {"task": "data/ or checker/checker.cpp", "workflow": "diff/ or diff/program.yaml"}


def path_problem(
    value: object,
    *,
    folder: bool | None,
    of: Literal["task", "workflow"] = "task",
) -> str | None:
    """What is wrong with `value` as the path of a file or folder of a task
    or workflow, if anything. `folder` none takes either.
    """
    if not isinstance(value, str) or not value:
        return f"Give the path of a file or folder in the {of}, such as {_EXAMPLES[of]}."
    if value.startswith("/") or "\\" in value:
        return f"Give the path from the top of the {of}'s files, with forward slashes (/)."
    parts = value.removesuffix("/").split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "The path cannot have empty, . or .. parts."
    if any(part != part.strip(" ") for part in parts):
        return "No part of the path can start or end with a space."
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        return "The path cannot hold a control character, such as a tab or a new line."
    if "[" in value or value.startswith("!"):
        return "The path cannot hold [ or start with !, which Git reads as a pattern."
    if folder is True and not value.endswith("/"):
        return "This is a folder, so its path ends with /, such as data/."
    if folder is False and value.endswith("/"):
        return "This is one file, so its path does not end with /."
    return None


def has_path(paths: Collection[str], path: str) -> bool:
    """Whether `path` is among `paths`, or for a path ending in `/`, whether
    some path is under that folder.
    """
    if path.endswith("/"):
        return any(name.startswith(path) for name in paths)
    return path in paths


def names_path(entry: str, path: str) -> bool:
    return entry == path or (entry.endswith("/") and path.startswith(entry))


def named_by(paths: Iterable[str], entry: str) -> set[str]:
    return {path for path in paths if names_path(entry, path)}


class ConflictToken(str):
    """Names the state of one file as it was read. Opaque above the port."""

    __slots__ = ()


def blob_id(content: bytes) -> ConflictToken:
    """The id git gives a file holding `content`, which is its token."""
    return ConflictToken(hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest())


def joint_token(tokens: Mapping[str, str]) -> ConflictToken:
    """One token for several files read together, by path, a missing one's
    as empty, so a write over a change to any of them is a conflict."""
    joined = "\n".join(f"{path}:{token}" for path, token in sorted(tokens.items()))
    return ConflictToken(hashlib.sha256(joined.encode()).hexdigest())


@dataclass(frozen=True, slots=True)
class UploadInfo:
    """The size and SHA-256 of the bytes the git host's large-file store keeps
    for an upload. Its commit holds the pointer to them, which is what
    `content` and `size` describe.
    """

    size: int
    digest: str


@dataclass(frozen=True, slots=True)
class File:
    """One file as it was read. When it is an upload, `content` is the
    pointer. `version` holds the file as it was read, so the same bytes can be
    read again whole; none when the git host did not say.
    """

    path: str
    content: bytes
    token: ConflictToken
    upload: UploadInfo | None = None
    version: VersionId | None = None


class EntryKind(StrEnum):
    FILE = "file"
    DIRECTORY = "directory"


@dataclass(frozen=True, slots=True)
class TreeEntry:
    """One entry of a folder. `version` is the commit a file was listed
    at, which holds it as listed whatever the head has moved to since.
    `start` is none for an upload, whose commit holds only the pointer.
    `unicon` marks a file or folder Unicon writes itself, which a person reads
    but never changes.
    """

    path: str
    kind: EntryKind
    size: int | None = None
    upload: UploadInfo | None = None
    version: VersionId | None = None
    token: str | None = None
    start: str | None = None
    unicon: bool = False


UNTOKENED_REMOVAL = (
    "To remove a file, the save must say which version of it was read. Reload the files and "
    "try again."
)
UNTOKENED_FILE = "Reload the files, then remove this one again."

SMALL_FILE = 1024
"""The most bytes a file has for a listing to give its start: a row shows one
line or about 40 characters of it, and a larger file shows its size."""
START_CHARS = 80
"""The most characters of a small file's start a listing gives, enough for a
row's line with room to say whether more follows."""


def start_of(content: bytes) -> str | None:
    """A text file's first `START_CHARS` characters; none when it is not text."""
    if b"\x00" in content:
        return None
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text[:START_CHARS]


@dataclass(frozen=True, slots=True)
class Change:
    """One entry of a place's history. `author` is none when the git host knows
    no such account, the change has no author, or the platform made it.
    """

    version: VersionId
    author_id: int | None
    message: str
    at: datetime
    author: str | None = None
    """Given by the port where the git host names the author with the change,
    and filled in by the history otherwise."""


@dataclass(frozen=True, slots=True)
class Uploaded:
    """A file whose content is an upload already at the git host: the save
    writes the pointer to it rather than any bytes.
    """

    upload: uuid.UUID


@dataclass(frozen=True, slots=True)
class Edit:
    """One file as a save writes it: content none removes the file. A removal
    always carries its token.
    """

    content: bytes | Uploaded | None
    token: ConflictToken | None = None


@dataclass(frozen=True, slots=True)
class WrittenEdit:
    """One file as the write carries it, once an edit naming an upload has
    become the pointer to it, so nothing below has to ask where a file's bytes
    came from.
    """

    content: bytes | None
    token: ConflictToken | None = None


@dataclass(frozen=True, slots=True)
class FileSet:
    """Every file of a place at one version, by path, each with its token."""

    version: VersionId
    tokens: Mapping[str, ConflictToken]
    sizes: Mapping[str, int] = field(default_factory=dict)

    def has(self, path: str) -> bool:
        return has_path(self.tokens.keys(), path)

    def under(self, path: str) -> dict[str, ConflictToken]:
        """The file at `path`, or every file under it when it ends in `/`."""
        if path.endswith("/"):
            return {name: token for name, token in self.tokens.items() if name.startswith(path)}
        return {path: self.tokens[path]} if path in self.tokens else {}

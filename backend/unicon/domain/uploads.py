"""The rules a file follows from the slot it is asked for to the commit that
holds it. Files never pass through the platform: the browser sends the bytes
to the git host's large-file store, and the commit carries a pointer to them.

A pointer names bytes by their hash alone, and a grading machine's checkout
serves one from the org's shared store without asking the git host, so text that
happens to parse as a pointer would read another run's file.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Literal

from unicon.domain.content import UNSAFE_CHARACTERS, UploadInfo, long_name_problem
from unicon.domain.errors import InvalidInputs

LIFETIME = timedelta(days=2)
CONTENT_TYPE_MAX = 255
OPEN_MAX = 200
"""The most files one person holds for a task before a submit uses them:
several folder inputs of dozens of files each, sent twice over. The same file
asked for again is one: a page opened again asks anew for each."""
ASKED_MAX = 2_000
"""How often they may ask for those, the same file again included."""
OPEN_SUBMISSIONS = 2
"""How many whole submissions' worth of bytes one person's open uploads for
a task may declare together: one submission's files and one more try."""

DIGEST_CHARACTERS = frozenset("0123456789abcdef")
DIGEST_LENGTH = 64

POINTER_V1 = "https://git-lfs.github.com/spec/v1"
POINTER_LEGACY = "https://hawser.github.com/spec/v1"
POINTER_GIT_MEDIA = "http://git-media.io/v/2"
POINTER_MARK = re.compile(rb"git-media|hawser|git-lfs")
"""What git-lfs wants to see in a blob's first bytes before it parses them."""
POINTER_MAX = 1024
"""How much of a blob git-lfs reads when it asks whether it is a pointer:
the first this many bytes, of a blob of any length."""


class UploadStatus(StrEnum):
    WAITING = "waiting"
    VERIFIED = "verified"
    CONSUMED = "consumed"


PartUploadStatus = Literal["open", "finishing", "stored", "refused", "aborted"]

OPEN = (UploadStatus.WAITING, UploadStatus.VERIFIED)
"""The statuses of an upload that counts against its owner's allowance: its
bytes may be on the way or already at the git host, and no commit holds them."""


class UploadPurpose(StrEnum):
    """What an upload is for, which decides the place its bytes go into."""

    SUBMISSION = "submission"
    TASK_FILE = "task_file"
    WORKFLOW_FILE = "workflow_file"


def open_bytes(submission_limit: int) -> int:
    return OPEN_SUBMISSIONS * submission_limit


def pointer_text(digest: str, size: int) -> bytes:
    """The git-lfs pointer a commit holds in place of an object's bytes."""
    return f"version {POINTER_V1}\noid sha256:{digest}\nsize {size}\n".encode()


def is_pointer(content: bytes) -> bool:
    """Whether git-lfs could read this content as a pointer rather than as
    the file itself. Whatever follows a line that opens a pointer counts,
    because what matters is what a checkout would do with it and not
    whether it is well formed.
    """
    head = content[:POINTER_MAX]
    if not POINTER_MARK.search(head):
        return False
    first = head.strip().split(b"\n", 1)[0].strip()
    specs = (POINTER_V1, POINTER_LEGACY, POINTER_GIT_MEDIA)
    return any(first == f"version {spec}".encode() for spec in specs)


def read_pointer(content: bytes) -> tuple[str, int] | None:
    """The digest and size a pointer names, or none when this is not one the
    platform wrote. `is_pointer` is the wider test, for refusing content that
    a checkout would act on.
    """
    if not is_pointer(content):
        return None
    lines = content.decode("utf-8", "replace").splitlines()
    if len(lines) != 3 or not lines[1].startswith("oid sha256:"):
        return None
    digest = lines[1].removeprefix("oid sha256:")
    size = lines[2].removeprefix("size ")
    if digest_problem(digest) is not None or not size.isdigit():
        return None
    return digest, int(size)


POINTER_LEAST = len(pointer_text("0" * DIGEST_LENGTH, 0))
POINTER_MOST = len(pointer_text("0" * DIGEST_LENGTH, 10**19 - 1))
"""A file of any size outside these is not an upload, known without reading it."""


def may_be_pointer(size: int | None) -> bool:
    """Whether a file of `size` bytes could be a pointer the platform wrote."""
    return size is not None and POINTER_LEAST <= size <= POINTER_MOST


def upload_info(content: bytes) -> UploadInfo | None:
    """What an upload holds, or none for a typed file."""
    named = read_pointer(content)
    return UploadInfo(size=named[1], digest=named[0]) if named is not None else None


ATTRIBUTES_FILE = ".gitattributes"
"""The git host's file API applies these rules as they stand at each file it
writes, so a pointer written under an `lfs` rule is stored as a second object:
the list is removed before files are written and written after them. A
workflow's lists none: a job reads another repository's large files without
its token."""


QUOTED = {
    **{character: f"\\\\{character}" for character in "*?[]"},
    "\\": "\\\\\\\\",
    '"': '\\"',
}
"""Each character `attributes_text` writes otherwise: glob characters escaped
for the pattern, then that and a quote escaped again for git's C quoting."""


def attributes_text(paths: Iterable[str]) -> bytes:
    """The `.gitattributes` naming each path as a large file. A path starting
    with `!` is escaped too, since git reads an unescaped `!` as a pattern that
    excludes the file."""
    lines = []
    for path in sorted(paths):
        escaped = "".join(QUOTED.get(character, character) for character in path)
        if path.startswith("!"):
            escaped = "\\\\" + escaped
        lines.append(f'"{escaped}" filter=lfs diff=lfs merge=lfs -text\n')
    return "".join(lines).encode()


def refuse_pointer(path: str, content: bytes) -> None:
    """Refuse content someone typed that a checkout would not read as itself:
    a large-file pointer, or a file of the rules that decide what is one.
    """
    if path == ATTRIBUTES_FILE or path.endswith(f"/{ATTRIBUTES_FILE}"):
        problem = (
            f"A file called {ATTRIBUTES_FILE} cannot be saved here, since it would change how "
            "the files beside it are kept. Remove it."
        )
    elif is_pointer(content):
        problem = (
            "This text is a pointer to a large file, which cannot be saved as text. Upload the "
            "file itself instead."
        )
    else:
        return
    raise InvalidInputs(problem, errors=[{"input": path, "message": problem}])


UNREADABLE_FILE = "The file's details did not come through right. Choose the file again."
EMPTY_FILE = "The file is empty. Choose a file with something in it."


def digest_problem(digest: str) -> str | None:
    if len(digest) != DIGEST_LENGTH or any(each not in DIGEST_CHARACTERS for each in digest):
        return UNREADABLE_FILE
    return None


def size_problem(size: object, *, empty: bool = False) -> str | None:
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        return UNREADABLE_FILE
    if size == 0 and not empty:
        return EMPTY_FILE
    return None


GIT_FOLDER = ".git"
"""The one name git keeps for itself, refused in any case, with trailing dots
and as its short name `git~1`, as git does (`core.protectNTFS`, on by default)."""


def filename_problem(name: str) -> str | None:
    if not name:
        return "A file name cannot be empty."
    if problem := long_name_problem(name):
        return problem
    if name in (".", "..") or "/" in name:
        return "A file name cannot include a folder."
    if any(
        character in UNSAFE_CHARACTERS or ord(character) < 32 or character == "\x7f"
        for character in name
    ):
        return 'A file name cannot hold any of \\ ? # % : * " < > | or control characters.'
    if name != name.strip():
        return "A file name cannot start or end with a space."
    if name.lower().rstrip(".") == GIT_FOLDER or name.lower() == "git~1":
        return f"A file cannot be called {GIT_FOLDER}, since git keeps its own data there."
    if name == ATTRIBUTES_FILE:
        return (
            f"A file cannot be called {ATTRIBUTES_FILE}, since it would change how the files "
            "beside it are kept."
        )
    return None


@dataclass(frozen=True, slots=True)
class Door:
    """Where at the git host the proxy sends one file's bytes or reads them
    from, with `authorization` in place of whatever the browser sent, so
    neither reaches the browser.
    """

    path: str
    authorization: str

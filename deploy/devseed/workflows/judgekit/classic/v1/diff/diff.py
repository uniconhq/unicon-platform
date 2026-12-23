"""The classic workflow's diff script: two files match when they hold the same
words in the same order, as testlib's `wcmp` compares, a vertical tab or form
feed being part of a word. They are compared as bytes, in blocks, so the memory
is a few blocks however long a word is.
"""

import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

BLOCK = 1 << 18
SPACE = frozenset(b" \t\r\n")
NOT_SPACE = (b"\x0b", b"\x0c")
"""The bytes `bytes.split` splits on that are part of a word here."""
WORD = re.compile(rb"[^ \t\r\n]+")
DATA = Path("/data")
OUTBOX = Path("/box/out")


def main() -> int:
    if same(DATA / "output" / "stdout", DATA / "answer"):
        (OUTBOX / "verdict").write_text("accepted\n")
        (OUTBOX / "score").write_text("1\n")
    else:
        (OUTBOX / "verdict").write_text("wrong_answer\n")
        (OUTBOX / "score").write_text("0\n")
    return 0


def same(actual: Path, expected: Path) -> bool:
    with actual.open("rb") as left, expected.open("rb") as right:
        ours, theirs = spaced(left), spaced(right)
        a = b = b""
        while True:
            a = a or next(ours, b"")
            b = b or next(theirs, b"")
            if not a or not b:
                return not a and not b
            length = min(len(a), len(b))
            if a[:length] != b[:length]:
                return False
            a, b = a[length:], b[length:]


def spaced(stream: BinaryIO) -> Iterator[bytes]:
    """The stream's words, each pair one space apart, in non-empty blocks. A
    word that runs over the end of a block goes on in the next block's first,
    with nothing between.
    """
    started = parted = False
    for block in iter(lambda: stream.read(BLOCK), b""):
        found = split(block)
        if not found:
            parted = True
            continue
        joined = b" ".join(found)
        if started and (parted or block[0] in SPACE):
            joined = b" " + joined
        yield joined
        started = True
        parted = block[-1] in SPACE


def split(block: bytes) -> list[bytes]:
    """The words of one block, at the speed of `bytes.split` unless the block
    holds a byte that splits there but not here."""
    if any(byte in block for byte in NOT_SPACE):
        return WORD.findall(block)
    return block.split()


if __name__ == "__main__":
    sys.exit(main())

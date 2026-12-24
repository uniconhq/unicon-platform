"""Answers up to 40 questions about a path whose summit is known, and finishes
however the contestant behaves."""

from pathlib import Path
from typing import BinaryIO

n, summit = map(int, Path("/data/input").read_text().split())


def tell(replies: BinaryIO, number: int) -> bool:
    try:
        replies.write(f"{number}\n".encode())
    except BrokenPipeError:
        return False
    return True


def height(post: int) -> int:
    # Down the far side the heights are odd, so no two posts are level.
    return 2 * n - 2 * (summit - post) if post <= summit else 2 * n - 2 * (post - summit) - 1


def judge() -> str:
    with open("/pipes/from_contestant") as questions, open("/pipes/to_contestant", "wb", buffering=0) as replies:
        if not tell(replies, n):
            return "wrong_answer"
        for asked in range(41):
            words = questions.readline().split()
            if len(words) != 2 or not words[1].isdecimal() or not 1 <= int(words[1]) <= n:
                return "wrong_answer"
            if words[0] == "!":
                return "accepted" if int(words[1]) == summit else "wrong_answer"
            if words[0] != "?" or asked == 40 or not tell(replies, height(int(words[1]))):
                return "wrong_answer"
    return "wrong_answer"


Path("/box/out/verdict").write_text(f"{judge()}\n")

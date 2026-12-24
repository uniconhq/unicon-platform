"""Did the solution print the same words as `answer`? Two numbers count as the
same word when they are within 0.000001 of each other."""

import math
from pathlib import Path

OUTBOX = Path("/box/out")
CLOSE = 1e-6


def same(got: str, want: str) -> bool:
    if got == want:
        return True
    try:
        a, b = float(got), float(want)
    except ValueError:
        return False
    return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= CLOSE * max(1, abs(b))


got = Path("/data/output/stdout").read_text(errors="replace").split()
want = Path("/data/answer").read_text(errors="replace").split()
right = len(got) == len(want) and all(map(same, got, want))
(OUTBOX / "verdict").write_text("accepted\n" if right else "wrong_answer\n")
(OUTBOX / "score").write_text("1\n" if right else "0\n")

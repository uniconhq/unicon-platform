"""Do the two piles differ as little as they can? The numbers may be parted by
any spaces and line breaks, and anything else is a wrong answer."""

from pathlib import Path

OUTBOX = Path("/box/out")
n, *weights = map(int, Path("/data/input").read_text().split())
best = int(Path("/data/answer").read_text())
words = Path("/data/output/stdout").read_text(errors="replace").split()
right = False
if words and all(word.isdecimal() and 1 <= int(word) <= n for word in words) and len(set(map(int, words))) == len(words) < n:
    first = sum(weights[int(word) - 1] for word in words)
    right = abs(sum(weights) - 2 * first) == best
(OUTBOX / "verdict").write_text("accepted\n" if right else "wrong_answer\n")
(OUTBOX / "score").write_text("1\n" if right else "0\n")

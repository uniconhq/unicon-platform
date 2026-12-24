"""Do the two piles differ as little as they can?"""

from pathlib import Path

OUTBOX = Path("/box/out")
n, *weights = map(int, Path("/data/input").read_text().split())
best = int(Path("/data/answer").read_text())
line = Path("/data/output/stdout").read_text().strip("\n")
pile = [int(word) for word in line.split(" ")]
right = False
if all(1 <= i <= n for i in pile) and len(set(pile)) == len(pile) < n:
    first = sum(weights[i - 1] for i in pile)
    right = abs(sum(weights) - 2 * first) == best
(OUTBOX / "verdict").write_text("accepted\n" if right else "wrong_answer\n")
(OUTBOX / "score").write_text("1\n" if right else "0\n")

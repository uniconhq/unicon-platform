"""How much of the best possible value was packed? A list that is too heavy,
repeats an item or names one that is not there packs nothing."""

from pathlib import Path

OUTBOX = Path("/box/out")
cap, n, *rest = map(int, Path("/data/input").read_text().split())
items = list(zip(rest[::2], rest[1::2]))
best = int(Path("/data/answer").read_text())
words = Path("/data/output/stdout").read_text(errors="replace").split()
score = 0.0
if all(word.isdecimal() and 1 <= int(word) <= n for word in words) and len(set(words)) == len(words):
    chosen = [items[int(word) - 1] for word in words]
    if sum(weight for weight, _ in chosen) <= cap:
        score = sum(value for _, value in chosen) / best
(OUTBOX / "verdict").write_text("accepted\n" if score == 1 else "wrong_answer\n")
(OUTBOX / "score").write_text(f"{score}\n")

"""How many houses does at least one mast reach?"""

from pathlib import Path

OUTBOX = Path("/box/out")
n, masts, reach, h, *rest = map(int, Path("/data/input").read_text().split())
words = Path("/data/output/stdout").read_text(errors="replace").split()
valid = len(words) == 2 * masts and all(word.isdecimal() and int(word) < n for word in words)
reached = 0
if valid:
    placed = list(zip(map(int, words[::2]), map(int, words[1::2])))
    reached = sum(any(abs(x - a) <= reach and abs(y - b) <= reach for a, b in placed) for x, y in zip(rest[::2], rest[1::2]))
(OUTBOX / "verdict").write_text("valid\n" if valid else "invalid\n")
(OUTBOX / "value").write_text(f"{reached}\n")

"""How long is the tour, back to its first roof? An order that misses a roof has no
length."""

from pathlib import Path

OUTBOX = Path("/box/out")
n, *rest = map(int, Path("/data/input").read_text().split())
roofs = list(zip(rest[::2], rest[1::2]))
words = Path("/data/output/stdout").read_text(errors="replace").split()
valid = all(word.isdecimal() for word in words) and sorted(map(int, words)) == list(range(1, n + 1))
if valid:
    tour = [roofs[int(word) - 1] for word in words]
    length = sum(abs(a - c) + abs(b - d) for (a, b), (c, d) in zip(tour, tour[1:] + tour[:1]))
    (OUTBOX / "cost").write_text(f"{length}\n")
(OUTBOX / "verdict").write_text("valid\n" if valid else "invalid\n")

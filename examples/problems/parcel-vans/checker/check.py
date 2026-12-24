"""What do the parcels in the vans pay together? A loading that breaks a rule
pays nothing."""

from pathlib import Path

OUTBOX = Path("/box/out")
vans, most, n, *rest = map(int, Path("/data/input").read_text().split())
parcels = list(zip(rest[::2], rest[1::2]))
[given] = Path("/data/output").iterdir()
lines = given.read_text(errors="replace").rstrip("\n").split("\n")


def pays() -> int | None:
    seen = set()
    if len(lines) > vans:
        return None
    for line in lines:
        words = line.split()
        if not all(word.isdecimal() and 1 <= int(word) <= n for word in words):
            return None
        van = [int(word) for word in words]
        if len(set(van)) != len(van) or seen & set(van) or sum(parcels[i - 1][0] for i in van) > most:
            return None
        seen |= set(van)
    return sum(parcels[i - 1][1] for i in seen)


total = pays()
(OUTBOX / "verdict").write_text("invalid\n" if total is None else "valid\n")
(OUTBOX / "value").write_text(f"{total or 0}\n")

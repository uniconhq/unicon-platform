"""Adds up exact fractions, which is far more care than the task needs."""

from fractions import Fraction

seen = {}
with open("/data/input") as lines:
    for line in lines:
        name, text = line.rstrip("\n").split(";")
        seen.setdefault(name, []).append(Fraction(text))
for name in sorted(seen):
    degrees = seen[name]
    print(name, f"{float(min(degrees)):.1f}", f"{float(sum(degrees) / len(degrees)):.6f}", f"{float(max(degrees)):.1f}")

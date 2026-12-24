"""Over the readings that were missing: `value`, the share given to within
0.5 cm, and `cost`, the average distance, at most 50 cm for any one."""

import math
from pathlib import Path

OUTBOX = Path("/box/out")
CLOSE, MOST = 0.5, 50.0
seen = Path("/data/input").read_text().split()[1:]
truth = list(map(float, Path("/data/answer").read_text().split()))
try:
    given = list(map(float, Path("/data/output/stdout").read_text(errors="replace").split()))
except ValueError:
    given = []
if len(given) != len(truth) or not all(map(math.isfinite, given)):
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    off = [abs(got - want) for word, got, want in zip(seen, given, truth) if word == "?"]
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "value").write_text(f"{sum(d <= CLOSE + 1e-9 for d in off) / len(off):.6f}\n")
    (OUTBOX / "cost").write_text(f"{sum(min(d, MOST) for d in off) / len(off):.6f}\n")

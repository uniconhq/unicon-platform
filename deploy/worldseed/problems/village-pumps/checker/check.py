"""Log loss over the ids the answer file holds. The file must cover every id
of the test data with a chance from 0 to 1, whichever of them are scored."""

import csv
import math
from pathlib import Path

OUTBOX = Path("/box/out")
LEAST = 1e-6


def rows(path):
    with path.open(newline="", encoding="utf-8", errors="replace") as file:
        return list(csv.DictReader(file))


def chances(path, wanted):
    given = rows(path)
    if not given or set(given[0]) != {"id", "needs_repair"} or len(given) != len(wanted):
        return None
    try:
        found = {row["id"]: float(row["needs_repair"]) for row in given}
    except (TypeError, ValueError):
        return None
    return found if set(found) == wanted and all(0 <= p <= 1 for p in found.values()) else None


handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
found = chances(handed_in, {row["id"] for row in rows(Path("/data/input"))})
truth = {row["id"]: row["needs_repair"] == "1" for row in rows(Path("/data/answer"))}
if found is None:
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    loss = 0.0
    for i, broken in truth.items():
        chance = min(max(found[i], LEAST), 1 - LEAST)
        loss -= math.log(chance if broken else 1 - chance)
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "cost").write_text(f"{loss / len(truth):.6f}\n")

"""The root mean squared error over the ids the answer file holds. The file
must cover every id of the test data, whichever of them are scored."""

import csv
import math
from pathlib import Path

OUTBOX = Path("/box/out")


def rows(path):
    with path.open(newline="", encoding="utf-8", errors="replace") as file:
        return list(csv.DictReader(file))


def predictions(path, wanted):
    given = rows(path)
    if not given or set(given[0]) != {"id", "hires"} or len(given) != len(wanted):
        return None
    try:
        found = {row["id"]: float(row["hires"]) for row in given}
    except (TypeError, ValueError):
        return None
    return found if set(found) == wanted and all(map(math.isfinite, found.values())) else None


handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
found = predictions(handed_in, {row["id"] for row in rows(Path("/data/input"))})
truth = {row["id"]: float(row["hires"]) for row in rows(Path("/data/answer"))}
if found is None:
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    error = math.sqrt(sum((found[i] - y) ** 2 for i, y in truth.items()) / len(truth))
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "cost").write_text(f"{error:.6f}\n")

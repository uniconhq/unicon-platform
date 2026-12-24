"""Balanced accuracy: the share found of each kind of fault, averaged."""

import csv
from pathlib import Path

OUTBOX = Path("/box/out")


def rows(path):
    with path.open(newline="", encoding="utf-8", errors="replace") as file:
        return list(csv.DictReader(file))


truth = {row["id"]: row["fault"] for row in rows(Path("/data/answer"))}
file = Path("/data/output/submission.csv")
given = rows(file) if file.is_file() else []
found = {row.get("id"): row.get("fault") for row in given}
if set(found) != set(truth) or len(given) != len(truth) or set(given[0]) != {"id", "fault"}:
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    shares = []
    for kind in sorted(set(truth.values())):
        ids = [i for i, fault in truth.items() if fault == kind]
        shares.append(sum(found[i] == kind for i in ids) / len(ids))
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "value").write_text(f"{sum(shares) / len(shares):.6f}\n")

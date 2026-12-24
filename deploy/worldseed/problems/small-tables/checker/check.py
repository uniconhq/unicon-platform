"""The share of test rows given their true label."""

import csv
from pathlib import Path

OUTBOX = Path("/box/out")


def rows(path):
    with path.open(newline="", encoding="utf-8", errors="replace") as file:
        return list(csv.DictReader(file))


truth = {row["id"]: row["label"] for row in rows(Path("/data/answer"))}
file = Path("/data/output/submission.csv")
given = rows(file) if file.is_file() else []
found = {row.get("id"): row.get("label") for row in given}
if len(given) != len(truth) or set(found) != set(truth):
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "value").write_text(f"{sum(found[i] == label for i, label in truth.items()) / len(truth):.6f}\n")

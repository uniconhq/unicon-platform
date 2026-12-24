"""`value`, the share of tickets sent to the right team, and `cost`, the
average hours lost, by which wrong team a ticket went to."""

import csv
from pathlib import Path

OUTBOX = Path("/box/out")
TEAMS = {"account", "billing", "devices", "network"}
OFFICE = {"account", "billing"}


def rows(path):
    with path.open(newline="", encoding="utf-8", errors="replace") as file:
        return list(csv.DictReader(file))


def hours(sent, right):
    """The two teams of one office pass a ticket on faster."""
    if sent == right:
        return 0
    return 2 if (sent in OFFICE) == (right in OFFICE) else 6


handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
truth = {row["id"]: row["team"] for row in rows(Path("/data/answer"))}
given = rows(handed_in)
found = {row.get("id"): row.get("team") for row in given}
if len(given) != len(truth) or set(found) != set(truth) or not set(found.values()) <= TEAMS:
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "value").write_text(f"{sum(found[i] == team for i, team in truth.items()) / len(truth):.6f}\n")
    (OUTBOX / "cost").write_text(f"{sum(hours(found[i], team) for i, team in truth.items()) / len(truth):.6f}\n")

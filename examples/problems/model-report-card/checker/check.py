"""`value`, the share of right answers, and `cost`, the calibration error: how
far confidence and accuracy are apart in each fifth of the confidence scale,
weighted by the answers in it."""

import csv
from fractions import Fraction
from pathlib import Path

OUTBOX = Path("/box/out")


def rows(path):
    with path.open(newline="", encoding="utf-8", errors="replace") as file:
        return list(csv.DictReader(file))


def given(path, wanted):
    listed = rows(path)
    found = {row.get("id"): row for row in listed}
    if len(listed) != len(wanted) or set(found) != set(wanted):
        return None
    try:
        answers = {i: (row["answer"].strip().lower(), Fraction(row["confidence"])) for i, row in found.items()}
    except (AttributeError, KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return answers if all(0 <= sure <= 1 for _, sure in answers.values()) else None


handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
truth = {row["id"]: row["answer"] for row in rows(Path("/data/answer"))}
answers = given(handed_in, truth)
if answers is None:
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    fifths = [[] for _ in range(5)]
    for i, (answer, sure) in answers.items():
        fifths[min(int(sure * 5), 4)].append((answer == truth[i], sure))
    apart = sum(abs(sum(right for right, _ in fifth) - sum(sure for _, sure in fifth)) for fifth in fifths)
    (OUTBOX / "verdict").write_text("valid\n")
    (OUTBOX / "value").write_text(f"{sum(answers[i][0] == a for i, a in truth.items()) / len(truth):.6f}\n")
    (OUTBOX / "cost").write_text(f"{float(apart / len(truth)):.6f}\n")

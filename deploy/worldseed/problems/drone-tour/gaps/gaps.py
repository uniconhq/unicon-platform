"""The average gap to the shortest tour known, over the instances run. One with no
valid tour has twice the largest gap any valid tour has there."""

import json
from fractions import Fraction
from pathlib import Path

here = Path(__file__).parent
known = json.loads((here / "known.json").read_text())
gaps = []
for run in json.loads(Path("/data/runs.json").read_text())["runs"]:
    shortest, longest = known[run["key"]["input"]]
    length = run.get("reports", {}).get("cost")
    gap = Fraction((2 * longest if length is None else int(length)) - (2 if length is None else 1) * shortest, shortest)
    gaps.append(gap)
Path("/box/out/gap").write_text(f"{float(sum(gaps) / len(gaps)):.9f}\n")

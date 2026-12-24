"""Plays the contests of `examples/` on a running site and tries its cases,
and says where the site gives anything but what is expected.

    UNICON_E2E_URL=http://localhost:8080 uv run scripts/play-examples.py
    ... play-examples.py bayside-beginner-112 languages "limits: One group more"
    ... play-examples.py --small

A contest runs on its own clock for most of an hour, so they are played side by
side: `--at-once` as many as the machines keep up with.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("UNICON_E2E_URL", "http://localhost:8080")

from tests.examples import run
from tests.examples.people import too_busy


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("names", nargs="*", help="contests, groups of cases, or cases")
    parser.add_argument(
        "--small", action="store_true", help="what every change is tried on"
    )
    parser.add_argument("--only", choices=["contests", "cases"])
    parser.add_argument("--at-once", type=int, default=12, metavar="N")
    parser.add_argument("--cases-at-once", type=int, default=4, metavar="N")
    parser.add_argument("--report", type=Path, help="a JSON file for every result")
    asked = parser.parse_args()
    if asked.report:
        asked.report.parent.mkdir(parents=True, exist_ok=True)
    contests, cases = run.small() if asked.small else run.chosen(asked.names)
    contests = [] if asked.only == "cases" else contests
    cases = [] if asked.only == "contests" else cases
    began = time.time()
    runs = run.Runs(contests, cases, said=lambda line: print(line, flush=True))
    results = runs.all(asked.at_once, asked.cases_at_once)
    if asked.report:
        run.write_report(results, asked.report)
    if too_busy:
        print("The site was too busy to answer, and was asked again:")
        print("\n".join(f"    {each}" for each in too_busy))
    wrong = [each for each in results if not each.right]
    minutes = (time.time() - began) / 60
    print(
        f"{len(contests)} contests and {len(cases)} cases in {minutes:.0f} minutes: "
        f"{len(wrong)} not as expected"
    )
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()

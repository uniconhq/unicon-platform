"""Puts a running site under the load of a contest (`tests/load`) and says which
of the marks in `tests/load/marks.py` it reaches.

    UNICON_E2E_URL=http://localhost:8080 uv run scripts/load-site.py FOLDER rush
    ... load-site.py FOLDER rush --people 1000 --machines 3
    ... load-site.py FOLDER grading --machines 2
    ... load-site.py FOLDER uploads | sign-ins | leaderboard

FOLDER keeps the people between runs, signed in, and what each run found. Only for
a site made for this: it fills the disk and leaves its contests behind.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("UNICON_E2E_URL", "http://localhost:8080")

from tests.load import grading, leaderboard, rush, sign_ins, uploads


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("folder", type=Path)
    runs = parser.add_subparsers(dest="run", required=True)
    one = runs.add_parser("rush", help="a whole contest, its last minutes the busiest")
    one.add_argument("--people", type=int, default=500)
    one.add_argument("--machines", type=int, default=0, help="Standard ones to start")
    one.add_argument("--drain", type=int, default=90, help="minutes for what is left")
    one = runs.add_parser("grading", help="how many results a minute")
    one.add_argument("--machines", type=int, default=0)
    one = runs.add_parser("uploads", help="many small files, then 500 MB ones")
    one.add_argument("--small", type=int, default=300)
    one.add_argument("--big", type=int, default=20)
    one = runs.add_parser("sign-ins", help="a lab behind one address")
    one.add_argument("--people", type=int, default=40)
    one = runs.add_parser("leaderboard", help="as submissions pile up")
    one.add_argument("--people", type=int, default=500)
    one.add_argument("--each", type=int, nargs="+", default=[10, 50, 250])
    asked = parser.parse_args()
    folder = asked.folder.resolve()
    match asked.run:
        case "rush":
            good = rush.run(folder, asked.people, asked.machines, asked.drain)
        case "grading":
            good = grading.run(folder, asked.machines)
        case "uploads":
            good = uploads.run(folder, asked.small, asked.big)
        case "sign-ins":
            good = sign_ins.run(asked.people)
        case _:
            good = leaderboard.run(folder, asked.people, asked.each)
    sys.exit(not good)


if __name__ == "__main__":
    main()

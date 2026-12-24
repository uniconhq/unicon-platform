"""Breaks one part of a running site at a time while 20 contestants submit, puts
it back, and checks that nothing was lost, doubled or scored wrong.

    UNICON_E2E_URL=http://localhost:8080 uv run scripts/break-site.py FOLDER
    ... break-site.py FOLDER forgejo network --times 10

With no case named it runs them all, but `disk` and `docker`, which restarts Docker,
where Docker Desktop runs the site, and `docker` where another site runs on it too.
FOLDER keeps the people between runs, and what each contestant sent. Only for a site
made for this.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("UNICON_E2E_URL", "http://localhost:8080")

from tests.breaking import run
from tests.breaking.cases import CASES
from tests.crowd import server


def main() -> None:
    listed = "\n".join(f"  {name:18}{case.what}" for name, case in CASES.items())
    parser = argparse.ArgumentParser(
        description=f"{__doc__}\ncases:\n{listed}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("cases", nargs="*", metavar="case")
    parser.add_argument("--times", type=int, default=1)
    parser.add_argument("--machines", type=int, default=2, help="at least 2")
    asked = parser.parse_args()
    if unknown := set(asked.cases) - set(CASES):
        parser.error(f"there is no case {', '.join(sorted(unknown))}")
    left_out = {"disk", "docker"} if server.on_desktop() else set()
    if others := server.others():
        if "docker" in asked.cases:
            parser.error(f"docker would stop what is not this site's: {others}")
        left_out.add("docker")
    names = asked.cases or [name for name in CASES if name not in left_out]
    print(f"cases: {', '.join(names)}")
    sys.exit(not run.run(asked.folder.resolve(), names, asked.times, asked.machines))


if __name__ == "__main__":
    main()

"""The verdict script of judgekit/interactive@v1. A judge that did not finish,
or whose values do not hold, gives a `values_error` and the run ends with it, so
this script only ever reads a judge that finished with its verdict. Its rules,
in order:

1. The judge's verdict stands when it is not `accepted`.
2. Otherwise a limit the contestant broke is the verdict, by its name, and its
   crash is `runtime_error`.
3. Otherwise the judge's `accepted`.
"""

import json
from pathlib import Path
from typing import Any

DATA = Path("/data")
OUTBOX = Path("/box/out")
ACCEPTED = "accepted"


def main() -> None:
    contestant = json.loads((DATA / "contestant").read_bytes())
    judge = json.loads((DATA / "judge").read_bytes())
    verdict = decide(contestant, judge)
    (OUTBOX / "verdict").write_text(f"{verdict}\n")
    (OUTBOX / "score").write_text("1\n" if verdict == ACCEPTED else "0\n")


def decide(contestant: dict[str, Any], judge: dict[str, Any]) -> str:
    verdict = str(judge["values"]["verdict"])
    if verdict != ACCEPTED or contestant["ended"] == "finished":
        return verdict
    return word(contestant)


def word(program: dict[str, Any]) -> str:
    return "runtime_error" if program["ended"] == "crashed" else str(program["ended"])


if __name__ == "__main__":
    main()

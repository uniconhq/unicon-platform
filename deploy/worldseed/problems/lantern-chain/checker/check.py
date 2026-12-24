"""Right when the output holds the answer's words, in order."""

from pathlib import Path

OUTBOX = Path("/box/out")
[given] = Path("/data/output").iterdir()
right = given.read_text(errors="replace").split() == Path("/data/answer").read_text().split()
(OUTBOX / "verdict").write_text("accepted\n" if right else "wrong_answer\n")
(OUTBOX / "score").write_text("1\n" if right else "0\n")

"""Is the file handed in the flag, and nothing else? Space around it is
forgiven, a letter in the wrong case is not."""

from pathlib import Path

OUTBOX = Path("/box/out")

handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
right = handed_in.read_text(errors="replace").strip() == Path("/data/answer").read_text().strip()
(OUTBOX / "verdict").write_text("accepted\n" if right else "wrong_answer\n")
(OUTBOX / "score").write_text("1\n" if right else "0\n")

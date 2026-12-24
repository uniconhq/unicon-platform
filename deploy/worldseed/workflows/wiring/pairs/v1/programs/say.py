from pathlib import Path

open("/pipes/to_turn", "w").write(Path("/data/word").read_text().strip())

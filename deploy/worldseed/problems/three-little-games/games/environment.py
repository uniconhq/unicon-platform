"""Plays the game its level is for: only Crossing has `=` in one, and only Crates
a crate, `o`."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    level = Path("/data/level").read_text()
    game = "crossing" if "=" in level else "crates" if "o" in level else "harvest"
    rules = Path(__file__).parent / "rules" / f"{game}.py"
    runpy.run_path(str(rules), run_name="__main__")

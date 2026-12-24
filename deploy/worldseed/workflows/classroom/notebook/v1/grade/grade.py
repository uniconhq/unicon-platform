import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

names = {"__name__": "__main__"}
cells = json.loads(Path("/data/notebook").read_text(encoding="utf-8"))["cells"]
for cell in cells:
    if cell["cell_type"] == "code":
        try:
            with redirect_stdout(StringIO()):
                exec("".join(cell["source"]), names)
        except Exception:  # The cells after it may still be right.
            continue
try:
    exec(Path("/data/test").read_text(encoding="utf-8"), names)
    passed = True
except Exception:
    passed = False
Path("/box/out/verdict").write_text("passed\n" if passed else "failed\n")
Path("/box/out/score").write_text("1\n" if passed else "0\n")

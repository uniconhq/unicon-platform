import json
from pathlib import Path

runs = json.loads(Path("/data/runs.json").read_text())["runs"]
counted = sum(run["reports"].get("lines", 0) for run in runs)
Path("/box/out/counted").write_text(str(counted))

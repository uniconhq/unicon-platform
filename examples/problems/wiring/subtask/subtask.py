import json
from pathlib import Path

runs = json.loads(Path("/data/runs.json").read_text())["runs"]
right = sum(run["reports"].get("score", 0) for run in runs)
Path("/box/out/points").write_text(str(10 * right if right == len(runs) else 3 * right))

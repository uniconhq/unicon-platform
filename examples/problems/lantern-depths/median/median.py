"""The median reward of the episodes, halfway between the middle two when they
are even in number. An episode with no reward counts as 0."""

import json
from pathlib import Path
from statistics import median

runs = json.loads(Path("/data/runs.json").read_text())["runs"]
rewards = [run.get("reports", {}).get("reward", 0) for run in runs]
Path("/box/out/median").write_text(f"{median(rewards)}\n")

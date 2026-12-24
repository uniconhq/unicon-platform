import json
from statistics import median

runs = json.load(open("/data/runs.json"))["runs"]
open("/box/out/middle", "w").write(str(median(run["reports"].get("score", 0) for run in runs)))

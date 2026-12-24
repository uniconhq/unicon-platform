import json

import numpy as np

runs = json.load(open("/data/runs.json"))["runs"]
open("/box/out/spread", "w").write(str(float(np.std([run["reports"]["score"] for run in runs]))))

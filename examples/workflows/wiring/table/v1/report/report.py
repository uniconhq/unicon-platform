import json
from pathlib import Path

right = json.loads(Path("/data/right").read_text())
printed = Path("/data/judge/stdout").read_text().strip()
Path("/box/out/told").write_text(f"{printed}, stopped by {right.get('stopped_by', 'nobody')}")

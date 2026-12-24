from pathlib import Path

open("/pipes/to_shout", "w").write(Path("/data/turned/stdout").read_text().strip())

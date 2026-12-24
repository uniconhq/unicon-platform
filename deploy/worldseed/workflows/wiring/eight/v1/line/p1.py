from pathlib import Path

number = int(Path("/data/start").read_text())
open("/pipes/to_p2", "w").write(str(number + 1))

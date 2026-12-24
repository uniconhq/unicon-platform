from pathlib import Path

code = Path("/data/code").read_text().splitlines()
Path("/box/out/lines").write_text(str(sum(1 for line in code if line.strip())))

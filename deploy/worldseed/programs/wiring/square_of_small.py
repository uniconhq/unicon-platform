from pathlib import Path

side = int(Path("/data/input").read_text())

if side < 12:
    print(side * side)
else:
    print("too big")

from pathlib import Path

number = Path("/data/paper").read_text().split()[0]
Path("/box/out/score").write_text(f"{number}\n")

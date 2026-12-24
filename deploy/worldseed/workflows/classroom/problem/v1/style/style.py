"""A share of 1 for how tidy the code is: a third each for no line over 88
characters, no tab, and a comment or docstring at the top."""

from pathlib import Path

[code] = [p for p in Path("/data/code").iterdir() if p.is_file()] if Path("/data/code").is_dir() else [Path("/data/code")]
lines = code.read_text(errors="replace").splitlines()
first = next((line.strip() for line in lines if line.strip()), "")
kept = [
    all(len(line) <= 88 for line in lines),
    not any("\t" in line for line in lines),
    first.startswith(("#", '"""', "'''", "//", "/*")),
]
Path("/box/out/style").write_text(f"{sum(kept) / 3:.6f}\n")

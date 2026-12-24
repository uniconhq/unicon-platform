"""Calls the contestant's longest_climb on the numbers of the first line; the second
has the right answer. Their file may have any name."""

import importlib
import pkgutil
import sys
from pathlib import Path

[name] = [m.name for m in pkgutil.iter_modules([sys.path[0]]) if m.name != "harness" and not m.name.startswith("_")]
heights, right = Path("/data/input").read_text().strip().split("\n")
got = importlib.import_module(name).longest_climb(list(map(int, heights.split())))
Path("/box/out/verdict").write_text("accepted\n" if got == int(right) else "wrong_answer\n")
Path("/box/out/score").write_text("1\n" if got == int(right) else "0\n")

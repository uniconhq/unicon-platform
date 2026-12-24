"""Calls the contestant's `answer` in this same program, so both have the same
packages."""

from importlib.metadata import version
from pathlib import Path

from solution import answer

Path("/box/out/packaging").write_text(version("packaging").split(".")[0] + "\n")
Path("/box/out/contestant").write_text(f"{answer()}\n")

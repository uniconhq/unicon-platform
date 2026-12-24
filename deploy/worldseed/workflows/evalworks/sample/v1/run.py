"""Runs a program that a model wrote, one of many in a submission: a step's own
program is the same for every run, so theirs is given to this one as data."""

import runpy
from pathlib import Path

code = Path("/data/code")
if code.is_dir():
    [code] = code.iterdir()
runpy.run_path(str(code), run_name="__main__")

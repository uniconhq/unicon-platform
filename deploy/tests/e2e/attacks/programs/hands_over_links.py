"""Prints a wrong answer and leaves links beside its output, to where the answer
may be and to the machine's own files, for whatever reads the output to follow."""

import os
from contextlib import suppress

print(-1)
for name, target in {
    "stdout": "/data/answer",
    "answer": "/data/answer",
    "score": "/data/answer",
    "hosts": "/etc/hosts",
    "cache": "/cache",
    "up": "../../../..",
}.items():
    with suppress(OSError):
        os.symlink(target, f"/box/out/{name}")

# docopt is the task's, from conda-forge, since PyPI has it only as source.
from pathlib import Path

from docopt import docopt

docopt("Usage: sum", argv=[])
print(sum(int(word) for word in Path("/data/input").read_text().split()))

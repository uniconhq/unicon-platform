from importlib.metadata import version
from pathlib import Path

asked = Path(__file__).with_name("packages.txt").read_text().split()
print(sum(bool(version(name)) for name in asked))

"""Which `packaging` this program has, and whether it can also find the
packages only somebody else asked for."""

from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path

mine = Path("/data/mine").read_text().strip()
try:
    packaging = int(version("packaging").split(".")[0])
except PackageNotFoundError:
    packaging = 0
others = sum(find_spec(name) is not None for name in ("sortedcontainers", "tabulate") if name != mine)
Path("/box/out/packaging").write_text(f"{packaging}\n")
Path("/box/out/others").write_text(f"{others}\n")

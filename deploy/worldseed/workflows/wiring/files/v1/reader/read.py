from pathlib import Path

from part import say
from shout import shout

data = Path("/data")


def names(folder: Path) -> str:
    return "+".join(sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()))


found = [
    shout(say()),
    (data / "letter").read_text().strip(),
    names(data / "shelf"),
    f"{len((data / 'part').read_text().splitlines())} lines",
    (data / "notice").read_text().strip(),
    names(data / "notices"),
]
Path("/box/out/said").write_text(" | ".join(found))

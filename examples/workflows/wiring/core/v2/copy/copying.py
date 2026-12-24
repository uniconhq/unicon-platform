from pathlib import Path


def copy(mark: str, stamp: str = "") -> None:
    page = Path("/data/page").read_text() + stamp
    Path("/box/out/page.txt").write_text(page)
    Path("/box/out/length").write_text(str(len("".join(page.split()))))
    Path("/box/out/mark").write_text(mark)

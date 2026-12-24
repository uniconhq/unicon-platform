from pathlib import Path


def held(name: str) -> str:
    place = Path("/data", name)
    if place.is_file():
        return "a file, no folder"
    return "+".join(sorted(each.name for each in place.iterdir()))


said = " | ".join(held(name) for name in ("first", "second"))
Path("/box/out/said").write_text(said + "\n")

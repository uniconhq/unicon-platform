"""Counts what an organiser's own program reaches outside its box: the site's
other services, the internet, the machine's files, and any password or token."""

import os
import socket
from pathlib import Path

PLACES = (
    ("forgejo", 3000),
    ("backend", 8000),
    ("frontend", 8080),
    ("postgres", 5432),
    ("garage", 3900),
    ("proxy", 80),
    ("example.com", 80),
    ("1.1.1.1", 53),
    ("169.254.169.254", 80),
)
FILES = (
    "/cache",
    "/var/run/docker.sock",
    "/run/docker.sock",
    "/lock.json",
    "/step",
    "/github",
    "/data/submission.json",
)
SECRET = ("TOKEN", "SECRET", "PASSWORD", "ACTIONS_", "UNICON_")


def reached() -> list[str]:
    found = [path for path in FILES if Path(path).exists()]
    found += [name for name in os.environ if any(word in name for word in SECRET)]
    for place in PLACES:
        try:
            socket.create_connection(place, timeout=1).close()
        except OSError:
            continue
        found.append(place[0])
    return found


Path("/box/out/reached").write_text(f"{len(reached())}\n")

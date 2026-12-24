"""The keys orgs, contests and tasks are filed under. A key never changes or
names anything else: a rename changes the name, never the key.

A key is a UUID v7 in lower-case base32, which is short enough to sit in the
git host's repository and team names and uses only characters those allow.
"""

import base64
import uuid
from collections.abc import Callable

KeyMaker = Callable[[str], str]


def random_key(_name: str) -> str:
    """The one the platform runs with."""
    return base64.b32encode(uuid.uuid7().bytes).decode().rstrip("=").lower()


def key_from_name(name: str) -> str:
    """The name itself, for tests, so their ids read as the names they were
    made with."""
    return name

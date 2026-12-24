"""The site's settings, in two files: `.env` holds the ones its operator chooses,
which .env.example lists, and bootstrap only reads it. `.env.generated` holds what
bootstrap makes, or `.env.dev.generated` for the development version. Compose reads
both.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path

from dotenv.parser import parse_stream

CHOSEN = ".env"
GENERATED = ".env.generated"
GENERATED_FOR_DEVELOPMENT = ".env.dev.generated"
EXAMPLE = ".env.example"

HEADER = """\
# Written by bootstrap, don't edit. The settings you choose are in .env.
# Every secret of the site is here, and some cannot be made again: back it up.
"""

_REQUIRED = re.compile(r"\$\{(\w+):\?")


class MissingExample(Exception):
    """.env.example is not where it should be."""


def load(path: Path) -> dict[str, str]:
    """As Compose reads it. A missing file means no values, not an error."""
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    with path.open(encoding="utf-8") as file:
        for line in parse_stream(file):
            if line.error or (line.key and line.value is None):
                raise ValueError(
                    f"line {line.original.line} of {path.name} is not KEY=value"
                )
            if line.key and line.value is not None:
                values[line.key] = line.value
    return values


def defaults(directory: Path) -> dict[str, str]:
    """Every key the operator chooses, with the value it has until then."""
    example = directory / EXAMPLE
    if not example.exists():
        raise MissingExample(f"{example} is missing; it lists the operator's settings")
    return load(example)


def chosen(directory: Path) -> dict[str, str]:
    """The operator's settings, with the default for one that is empty."""
    given = load(directory / CHOSEN)
    return load(directory / EXAMPLE) | {k: v for k, v in given.items() if v}


def write(path: Path, values: dict[str, str]) -> None:
    """Whole or not at all: a truncated file reads as present and would have
    its lost secrets generated again.
    """
    lines = "".join(f"{key}={values[key]}\n" for key in sorted(values))
    partial = path.with_name(path.name + ".partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(f"{HEADER}\n{lines}".encode())
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    path.chmod(0o600)


def required(files: Iterable[Path]) -> set[str]:
    """The keys these compose files refuse to go without."""
    return {key for file in files for key in _REQUIRED.findall(file.read_text("utf-8"))}

"""Reading and writing deploy/.env, with .env.example as the template and
the only list of keys. A key the template does not mention is carried across
under ADDED_OUTSIDE_TEMPLATE rather than dropped, or the service that reads it
would stop working on the next run, and nothing would say why.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")

ADDED_OUTSIDE_TEMPLATE = "# Added outside the template"


class MissingTemplate(Exception):
    """.env.example is not where it should be."""


def load(path: Path) -> dict[str, str]:
    """A missing file means no values, not an error."""
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _ASSIGNMENT.match(line.strip())
        if match:
            values[match.group(1)] = match.group(2)
    return values


def render(template: Path, values: dict[str, str]) -> str:
    if not template.exists():
        raise MissingTemplate(f"{template} is missing; it is the list of keys")
    lines: list[str] = []
    in_template: set[str] = set()
    for line in template.read_text(encoding="utf-8").splitlines():
        match = _ASSIGNMENT.match(line)
        if match:
            in_template.add(match.group(1))
        if match and match.group(1) in values:
            lines.append(f"{match.group(1)}={values[match.group(1)]}")
        else:
            lines.append(line)
    extra = sorted(key for key in values if key not in in_template)
    if extra:
        lines += ["", ADDED_OUTSIDE_TEMPLATE]
        lines += [f"{key}={values[key]}" for key in extra]
    return "\n".join(lines) + "\n"


def defaults(template: Path) -> dict[str, str]:
    """The values checked into the template, which are never secrets."""
    if not template.exists():
        raise MissingTemplate(f"{template} is missing; it is the list of keys")
    return load(template)


def write(path: Path, template: Path, values: dict[str, str]) -> None:
    """Whole or not at all: a truncated .env reads as present and would have
    its lost secrets generated again.
    """
    rendered = render(template, values).encode("utf-8")
    partial = path.with_name(path.name + ".partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    os.replace(partial, path)
    path.chmod(0o600)

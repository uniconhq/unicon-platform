"""The image manifest: the one image every grading job runs in, and the one a
Standard grading machine is, which holds that same exec. Both are by digest,
because what a stack grades with must not change under it.

    {"images": {"exec": "ghcr.io/uniconhq/primitive-exec:v5.0.0@sha256:<64 hex>",
                "standard": "ghcr.io/uniconhq/standard:v5.0.0@sha256:<64 hex>"}}
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RELEASE_MANIFEST = "images.json"
LOCAL_MANIFEST = "images.local.json"

EXEC = "exec"
STANDARD = "standard"

_BY_DIGEST = re.compile(
    r"^[a-z0-9]+(?:[.-][a-z0-9]+)*(?::[0-9]+)?"
    r"(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?"
    r"@sha256:[0-9a-f]{64}$"
)


class ManifestError(ValueError):
    """The image manifest is missing or does not have the shape above."""


@dataclass(frozen=True)
class Manifest:
    path: Path
    images: dict[str, str]

    @property
    def exec(self) -> str:
        return self._image(EXEC)

    @property
    def standard(self) -> str:
        return self._image(STANDARD)

    def _image(self, name: str) -> str:
        if name not in self.images:
            raise ManifestError(f"{self.path}: `images` has no {name}")
        return self.images[name]


def is_by_digest(reference: str) -> bool:
    return bool(_BY_DIGEST.match(reference))


def choose(directory: Path, given: Path | None) -> Path:
    if given is not None:
        return given if given.is_absolute() else directory / given
    local = directory / LOCAL_MANIFEST
    return local if local.exists() else directory / RELEASE_MANIFEST


def load(path: Path) -> Manifest:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError(f"{path} is missing") from None
    except json.JSONDecodeError as failure:
        raise ManifestError(f"{path} is not JSON: {failure}") from None
    if not isinstance(document, dict):
        raise ManifestError(f"{path}: the top level is not an object")
    return Manifest(path=path, images=_images(path, document.get("images")))


def _images(path: Path, value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ManifestError(f"{path}: `images` is not an object")
    images: dict[str, str] = {}
    for name, reference in value.items():
        images[str(name)] = _digest(path, f"images.{name}", reference)
    return images


def _digest(path: Path, where: str, reference: Any) -> str:
    if not isinstance(reference, str) or not is_by_digest(reference):
        raise ManifestError(
            f"{path}: {where} is not an image reference by digest "
            "(name[:tag]@sha256:<64 hex>)"
        )
    return reference

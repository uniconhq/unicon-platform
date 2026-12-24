import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from unicon.domain.content import ConflictToken
from unicon.domain.ids import PublicationId, VersionId
from unicon.domain.publication_record import Check
from unicon.domain.save_effect import SaveEffect
from unicon.domain.yaml_models import Problem


@dataclass(frozen=True, slots=True)
class RequestEdit:
    """The task request as its editor sends it, whole."""

    request: Mapping[str, Any]
    token: ConflictToken


@dataclass(frozen=True, slots=True)
class Published:
    """`check` is where the publication stands while its save row has not
    let it go live, none otherwise; `regrade` the regrade it started, none
    when it started none now.
    """

    publication: PublicationId
    number: int
    grading_changed: bool
    changes: tuple[str, ...]
    notes: tuple[str, ...]
    regraded: int
    rescored: int
    effect: SaveEffect
    check: Check | None = None
    regrade: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class Preparing:
    preparation: uuid.UUID
    version: VersionId
    status: Literal["preparing"] = "preparing"


@dataclass(frozen=True, slots=True)
class Draft:
    """`errors` kept it from being published; for a valid save kept as a
    draft, `held_back` is what it would have changed about how the task
    grades.
    """

    version: VersionId
    errors: tuple[Problem, ...]
    held_back: tuple[str, ...]

"""Identifiers. Rows the package owns are keyed by UUID v7, which sorts by
creation time. Everything the git host holds is referred to by an opaque id the
port hands out: the package stores and compares those ids and never reads
inside one. Org, contest and task ids are built from keys, never names.
"""

import re
import uuid
from typing import NewType

OrgId = NewType("OrgId", str)
ContestId = NewType("ContestId", str)
TaskId = NewType("TaskId", str)
WorkspaceId = NewType("WorkspaceId", str)
VersionId = NewType("VersionId", str)
PublicationId = NewType("PublicationId", str)
SubmissionId = NewType("SubmissionId", str)
ThreadId = NewType("ThreadId", str)
WorkflowId = NewType("WorkflowId", str)
PipelineId = NewType("PipelineId", str)

COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
"""A commit's id, as a file read gives its version: SHA-1's or SHA-256's."""


def is_commit(text: str) -> bool:
    return COMMIT.fullmatch(text) is not None


def new_id() -> uuid.UUID:
    return uuid.uuid7()

"""A grading's pipeline at Forgejo Actions: starting it as the platform, with
a token of its own that reads only its submission, reading where it is and
its artifacts once it has ended, cancelling it, and deleting the tokens of
gradings that have ended.

What a pipeline runs is the task's own files at the publication's version;
the port hands Forgejo no steps.
"""

import uuid
from collections.abc import AsyncGenerator
from typing import Protocol

from unicon.domain.grading import Artifact, Dispatch, PipelineEnded, PipelineInput, PipelineState
from unicon.domain.ids import PipelineId, TaskId


class GradingPort(Protocol):
    async def start(self, row: Dispatch, run: PipelineInput) -> PipelineId:
        """Start the grading's pipeline, with `run` as its `run` input
        (`PipelineInput.text`). A grading of a submission is first given a token
        that reads that submission alone, which goes in `run`; it stays
        until `drop_token`. Started again, as after a start whose answer was
        lost, it gets a new token, and Forgejo cancels its earlier pipeline.
        `Rejected` when Forgejo answers without a pipeline, or the input is
        over its cap; `Unavailable` when no answer came back; `NotFound` when
        it knows no such publication.
        """
        ...

    async def cancel(self, task: TaskId, pipeline: PipelineId) -> None:
        """Stop the task's pipeline; one that has ended, or that Forgejo no
        longer has, stays as it is."""
        ...

    def read_event(self, kind: str, body: bytes) -> PipelineEnded | None:
        """The task's pipeline an event of `kind` says has ended, or none for
        any other event and for a body that does not read. The body holds the
        pipeline's inputs, a token among them, so no error quotes it."""
        ...

    async def token_holders(self) -> list[uuid.UUID]:
        """The gradings that hold a token `start` made."""
        ...

    async def drop_token(self, grading: uuid.UUID) -> None:
        """Delete the grading's token; one that is not there changes nothing."""
        ...

    async def pipeline_state(self, task: TaskId, pipeline: PipelineId) -> PipelineState:
        """Where Forgejo has the task's pipeline, with its jobs' statuses
        when it reads `blocked`. `NotFound` when it has no such pipeline;
        `Unavailable` when it did not answer.
        """
        ...

    async def artifacts(self, task: TaskId, pipeline: PipelineId) -> list[Artifact]:
        """The artifacts of the task's pipeline, listed afresh. `NotFound`
        when it has no such pipeline; `Unavailable` when it did not answer.
        """
        ...

    def artifact_zip(self, task: TaskId, artifact: int) -> AsyncGenerator[bytes]:
        """The zip of the task's artifact `artifact`, in chunks, only as far
        as the caller reads. `NotFound` when it is gone; `Unavailable` when
        Forgejo did not answer.
        """
        ...

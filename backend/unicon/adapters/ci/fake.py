"""The CI in memory: its grading area over its own records, sharing the
world's clock, record of calls and outage switch with the other fakes.

Each pipeline it starts is kept with what it was started with, waiting for a
machine until a test moves it. A second start of one grading cancels the
pipeline of the first, as the files' `concurrency` has Forgejo do.
`refuse_starts` makes that many starts answer without a pipeline, and
`lose_start_answer` starts the next one and then fails as if its answer were
lost.
"""

import secrets
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field, replace
from datetime import datetime

from unicon.adapters.fake_world import FakeWorld
from unicon.adapters.ids import parse_publication, parse_submission, pipeline_ended
from unicon.domain.errors import NotFound, Rejected, Unavailable
from unicon.domain.grading import (
    BLOCKED,
    DONE_STATUSES,
    Artifact,
    Dispatch,
    PipelineEnded,
    PipelineInput,
    PipelineState,
)
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import OrgId, PipelineId, TaskId
from unicon.domain.machines import OURS, Machine, Registration, Spec, labels_of

CHUNK = 64 * 1024
FAKE_SPEC = Spec(memory_mb=8192, cores=8, disk_gb=100)
"""The platform's one machine the fake CI starts with."""

WAITING = "waiting"
RUNNING = "running"


@dataclass
class StartedPipeline:
    task: TaskId
    dispatch: Dispatch
    run: PipelineInput
    text: str
    status: str = WAITING
    started: datetime | None = None
    jobs: tuple[str, ...] = ()
    gone: bool = False
    artifacts: dict[int, tuple[Artifact, bytes]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Token:
    value: str
    repo: str


class FakeCi:
    """The CI's records, which a test reads and turns as `fake.ci`, and its
    grading area over them.
    """

    def __init__(self, world: FakeWorld) -> None:
        self.pipelines: dict[PipelineId, StartedPipeline] = {}
        self.tokens: dict[uuid.UUID, Token] = {}
        self.refuse_starts = 0
        self.lose_start_answer = False
        self._artifacts = 0
        self._world = world
        self.grading = FakeGrading(self, world)
        self.runners: dict[int, tuple[OrgId | None, Machine]] = {}
        self.machines = FakeMachines(self, world)
        self.machine(None, labels_of(FAKE_SPEC, OURS))

    def machine(
        self, org: OrgId | None, labels: list[str], *, online: bool = True, name: str = ""
    ) -> Machine:
        """A runner of `org`, or of the platform's own, that has started with
        `labels`."""
        number = max(self.runners, default=0) + 1
        made = Machine(
            number,
            name or f"fake-{number}",
            online,
            frozenset(labels),
        )
        self.runners[made.id] = (org, made)
        return made

    async def aclose(self) -> None:
        return None

    def declare(self, machine: int, labels: list[str]) -> None:
        """The runner `machine` starts, declaring `labels`."""
        org, held = self.runners[machine]
        self.runners[machine] = (org, replace(held, online=True, labels=frozenset(labels)))

    def begin(self, run: PipelineId) -> None:
        """A machine begins the run now."""
        found = self.pipelines[run]
        found.status = RUNNING
        found.started = self._world.clock.now()

    def end(self, run: PipelineId, status: str = "success") -> None:
        """The run ends now as `status`."""
        self.pipelines[run].status = status

    def abandon(self) -> None:
        """Every run no machine took is cancelled, as the CI's own timeout
        for waiting jobs does."""
        for found in self.pipelines.values():
            if found.status == WAITING:
                found.status = "cancelled"

    def strand(self, run: PipelineId) -> None:
        """The run's machine died mid-job: that job failed, the next is
        left blocked."""
        found = self.pipelines[run]
        found.status = BLOCKED
        found.jobs = ("failure", BLOCKED)

    def forget(self, run: PipelineId) -> None:
        """The CI no longer has the run."""
        self.pipelines[run].gone = True

    def upload(self, run: PipelineId, name: str, content: bytes) -> int:
        """The run uploads the artifact `name`; its id."""
        self._artifacts += 1
        made = Artifact(self._artifacts, name, len(content))
        self.pipelines[run].artifacts[made.id] = (made, content)
        return made.id

    def reads(self, token: str, repo: str) -> bool:
        """Whether `token` reads `repo`."""
        return any(held == Token(token, repo) for held in self.tokens.values())

    def expire(self, run: PipelineId, name: str) -> None:
        """The run's artifact `name` expires."""
        found = self.pipelines[run].artifacts
        for key, (artifact, content) in list(found.items()):
            if artifact.name == name:
                found[key] = (Artifact(key, name, artifact.size, expired=True), content)


class FakeGrading:
    def __init__(self, ci: FakeCi, world: FakeWorld) -> None:
        self._ci = ci
        self._world = world

    async def start(self, row: Dispatch, run: PipelineInput) -> PipelineId:
        self._world.record(
            "start",
            PLATFORM,
            grading=row.grading,
            publication=row.publication,
            workflow=row.workflow,
            runs_on=tuple(run.runs_on),
        )
        self._world.check_up()
        task = parse_publication(row.publication)[0]
        repo, commit, token = "", "", ""
        if row.submission is not None and row.submission_version is not None:
            workspace, name, _ = parse_submission(row.submission)
            repo = f"{workspace.org}/{workspace.submission_repo(name)}"
            commit = str(row.submission_version)
            token = secrets.token_hex(20)
            self._ci.tokens[row.grading] = Token(token, repo)
        if self._ci.refuse_starts > 0:
            self._ci.refuse_starts -= 1
            raise Rejected("the CI answered without a run")
        try:
            text = run.text(row.grading, repo, commit, token)
        except ValueError as exc:
            raise Rejected(str(exc)) from None
        for found in self._ci.pipelines.values():
            if found.dispatch.grading == row.grading and found.status not in DONE_STATUSES:
                found.status = "cancelled"
        made = PipelineId(str(len(self._ci.pipelines) + 1))
        self._ci.pipelines[made] = StartedPipeline(task.id, row, run, text)
        if self._ci.lose_start_answer:
            self._ci.lose_start_answer = False
            raise Unavailable("the CI's answer to the start was lost")
        return made

    async def cancel(self, task: TaskId, pipeline: PipelineId) -> None:
        self._world.record("cancel", PLATFORM, task=task, pipeline=pipeline)
        self._world.check_up()
        held = self._ci.pipelines.get(pipeline)
        if held is not None and held.task == task and held.status not in DONE_STATUSES:
            held.status = "cancelled"

    def read_event(self, kind: str, body: bytes) -> PipelineEnded | None:
        return pipeline_ended(kind, body)

    async def token_holders(self) -> list[uuid.UUID]:
        self._world.record("token_holders", PLATFORM)
        self._world.check_up()
        return list(self._ci.tokens)

    async def drop_token(self, grading: uuid.UUID) -> None:
        self._world.record("drop_token", PLATFORM, grading=grading)
        self._world.check_up()
        self._ci.tokens.pop(grading, None)

    async def pipeline_state(self, task: TaskId, pipeline: PipelineId) -> PipelineState:
        self._world.record("pipeline_state", PLATFORM, task=task, pipeline=pipeline)
        held = self._held(task, pipeline)
        return PipelineState(held.status, held.started, held.jobs if held.status == BLOCKED else ())

    async def artifacts(self, task: TaskId, pipeline: PipelineId) -> list[Artifact]:
        self._world.record("artifacts", PLATFORM, task=task, pipeline=pipeline)
        # Newest first, as Forgejo lists them.
        held = self._held(task, pipeline).artifacts.values()
        return [artifact for artifact, _ in reversed(held)]

    async def artifact_zip(self, task: TaskId, artifact: int) -> AsyncGenerator[bytes]:
        self._world.record("artifact_zip", PLATFORM, task=task, artifact=artifact)
        self._world.check_up()
        for held in self._ci.pipelines.values():
            if held.task == task and not held.gone and artifact in held.artifacts:
                found, content = held.artifacts[artifact]
                if found.expired:
                    break
                for offset in range(0, len(content), CHUNK):
                    yield content[offset : offset + CHUNK]
                return
        raise NotFound(f"no artifact {artifact}")

    def _held(self, task: TaskId, pipeline: PipelineId) -> StartedPipeline:
        self._world.check_up()
        held = self._ci.pipelines.get(pipeline)
        if held is None or held.gone or held.task != task:
            raise NotFound(f"no pipeline {pipeline}")
        return held


class FakeMachines:
    def __init__(self, ci: FakeCi, world: FakeWorld) -> None:
        self._ci = ci
        self._world = world

    async def of(self, org: OrgId | None) -> list[Machine]:
        self._world.record("machines", PLATFORM, org=org)
        self._world.check_up()
        return [machine for owner, machine in self._ci.runners.values() if owner == org]

    async def create(self, org: OrgId | None, name: str) -> Registration:
        self._world.record("create_machine", PLATFORM, org=org, name=name)
        self._world.check_up()
        made = self._ci.machine(org, [], online=False, name=name)
        return Registration(made.id, str(uuid.uuid4()), secrets.token_hex(20))

    async def delete(self, org: OrgId | None, machine: int) -> None:
        self._world.record("delete_machine", PLATFORM, org=org, machine=machine)
        self._world.check_up()
        held = self._ci.runners.get(machine)
        if held is None or held[0] != org:
            raise NotFound(f"no runner {machine}")
        del self._ci.runners[machine]

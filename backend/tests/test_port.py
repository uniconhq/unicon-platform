"""The port speaks the platform's words, every implementation satisfies every
area, and every error code is unique; and the grading area behaves as the
port says on every CI behind it.
"""

import inspect
import json
import re
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import pytest

from tests.adapters.ci.fake_forgejo import FakeForgejo
from unicon import port
from unicon.adapters.fakes import FakeAdapters
from unicon.adapters.ids import TaskRef, WorkspaceRef, publication_id, submission_id
from unicon.domain import errors
from unicon.domain.errors import NotFound, Rejected, Unavailable, UniconError
from unicon.domain.grading import (
    DISPATCH_INPUT_MAX,
    GRADE_FILE,
    SAVE_FILE,
    Dispatch,
    PipelineInput,
    PipelineState,
)
from unicon.domain.ids import OrgId, PipelineId, TaskId, VersionId
from unicon.domain.machines import Machine
from unicon.domain.names import ContestantOwner
from unicon.port import Adapters
from unicon.testing import EXEC_IMAGE, FakeClock

HOST_WORDS = re.compile(
    r"\b(repo|repos|repository|repositories|tag|tags|team|teams"
    r"|issue|issues|collaborator|collaborators|branch|branches|webhook|topic)\b",
    re.I,
)

AREAS = {
    "identity": port.IdentityPort,
    "orgs": port.OrgPort,
    "content": port.ContentPort,
    "workspaces": port.WorkspacePort,
    "threads": port.ThreadPort,
    "workflows": port.WorkflowPort,
    "grading": port.GradingPort,
    "objects": port.ObjectStore,
    "uploads": port.UploadPort,
}


def test_the_port_names_nothing_of_the_host() -> None:
    for module in Path(inspect.getfile(port)).parent.glob("*.py"):
        source = module.read_text(encoding="utf-8")
        found = HOST_WORDS.search(source)
        assert found is None, f"{module.name}: {found}"


def test_every_area_operation_is_implemented() -> None:
    adapters = FakeAdapters()
    assert isinstance(adapters, Adapters)
    for area, protocol in AREAS.items():
        implementation = getattr(adapters, area)
        missing = [
            name
            for name in _operations(protocol)
            if not callable(getattr(implementation, name, None))
        ]
        assert missing == [], f"{type(adapters).__name__}.{area} lacks {missing}"


def test_every_error_code_is_unique() -> None:
    codes = [
        cls.code
        for cls in vars(errors).values()
        if inspect.isclass(cls)
        and issubclass(cls, UniconError)
        and cls
        not in (
            UniconError,
            errors.PortError,
            errors.ServiceError,
            errors.RegistrationRefused,
            errors.SubmitRefused,
        )
    ]
    assert len(codes) == len(set(codes))


def _operations(protocol: type) -> list[str]:
    return [
        name
        for name, member in inspect.getmembers(protocol)
        if not name.startswith("_") and inspect.isfunction(member)
    ]


# The grading area, on every CI behind it

ISLANDS = TaskRef("acme", "spring", "islands")
OTHER = TaskRef("acme", "spring", "other")
RUN = PipelineInput(
    ["r1"],
    ["mem-1gb", "cores-1", "ours"],
    {"solution": 5},
    {"solution": 256},
    EXEC_IMAGE,
)
CONTESTANT = WorkspaceRef("acme", "spring", ContestantOwner(uuid.UUID(int=1)))


class Ci(Protocol):
    unavailable: bool

    @property
    def grading(self) -> port.GradingPort: ...

    @property
    def machines(self) -> port.MachinePort: ...


class Started(Protocol):
    @property
    def text(self) -> str: ...


class Machines(Protocol):
    @property
    def pipelines(self) -> Mapping[PipelineId, Started]: ...

    def reads(self, token: str, repo: str) -> bool: ...

    def begin(self, run: PipelineId) -> None: ...

    def end(self, run: PipelineId, status: str = "success") -> None: ...

    def strand(self, run: PipelineId) -> None: ...

    def forget(self, run: PipelineId) -> None: ...

    def upload(self, run: PipelineId, name: str, content: bytes) -> int: ...

    def expire(self, run: PipelineId, name: str) -> None: ...

    def declare(self, machine: int, labels: list[str]) -> None: ...


@pytest.fixture(params=["fake", "forgejo"])
def ci(request: pytest.FixtureRequest, clock: FakeClock) -> Iterator[tuple[Ci, Machines]]:
    """A CI behind the grading area, and what moves its runs along as its
    machines would: the in-memory CI, and the Forgejo adapter over Forgejo's
    API in memory."""
    if request.param == "fake":
        adapters = FakeAdapters(clock=clock)
        yield adapters, adapters.ci
    else:
        forgejo = FakeForgejo(clock)
        yield forgejo, forgejo


def _dispatch(
    task: TaskRef = ISLANDS, number: int = 1, *, save: bool = False, submission: int = 1
) -> Dispatch:
    return Dispatch(
        grading=uuid.uuid4(),
        org=OrgId(task.org),
        publication=publication_id(task, number),
        workflow=SAVE_FILE if save else GRADE_FILE,
        submission=None if save else submission_id(CONTESTANT, task.task, submission),
        submission_version=None if save else VersionId("0" * 40),
    )


async def test_each_start_gives_a_pipeline_of_its_own(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, _ = ci

    first = await adapters.grading.start(_dispatch(), RUN)
    other = await adapters.grading.start(_dispatch(OTHER), RUN)
    second = await adapters.grading.start(_dispatch(save=True), RUN)

    assert len({first, other, second}) == 3


async def test_a_machine_is_made_listed_and_deleted_at_its_org_or_the_platforms_own(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    ours = len(await adapters.machines.of(None))

    made = await adapters.machines.create(OrgId("acme"), "lab-1")
    own = await adapters.machines.create(None, "big-1")
    listed = await adapters.machines.of(OrgId("acme"))

    assert made.uuid and made.token
    assert listed == [Machine(made.id, "lab-1", False, frozenset())]
    assert len(await adapters.machines.of(None)) == ours + 1
    assert await adapters.machines.of(OrgId("other")) == []
    machines.declare(made.id, ["mem-1gb", "org-acme"])
    assert await adapters.machines.of(OrgId("acme")) == [
        Machine(made.id, "lab-1", True, frozenset({"mem-1gb", "org-acme"}))
    ]
    with pytest.raises(NotFound):
        await adapters.machines.delete(None, made.id)
    await adapters.machines.delete(OrgId("acme"), made.id)
    await adapters.machines.delete(None, own.id)
    assert await adapters.machines.of(OrgId("acme")) == []
    assert len(await adapters.machines.of(None)) == ours
    with pytest.raises(NotFound):
        await adapters.machines.delete(OrgId("acme"), made.id)


async def test_a_run_input_names_the_submission_and_its_labels_and_stays_within_its_cap(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci

    row = _dispatch()
    run = await adapters.grading.start(row, RUN)
    saved = await adapters.grading.start(_dispatch(save=True), RUN)

    given = json.loads(machines.pipelines[run].text)
    token = given.pop("submission_token")
    assert given == {
        "submission_repo": f"acme/{CONTESTANT.submission_repo('islands')}",
        "submission_commit": "0" * 40,
        "runs_on": ["mem-1gb", "cores-1", "ours"],
        "exec_image": EXEC_IMAGE,
        "minutes": {"solution": 5},
        "memory": {"solution": 256},
        "runs": ["r1"],
        "line": str(row.grading),
    }
    assert token
    found = json.loads(machines.pipelines[saved].text)
    assert (found["submission_repo"], found["submission_token"]) == ("", "")
    many = {f"step-{index}": 5 for index in range(DISPATCH_INPUT_MAX // 10)}
    with pytest.raises(Rejected):
        await adapters.grading.start(_dispatch(), replace(RUN, minutes=many))
    with pytest.raises(Rejected):
        await adapters.grading.start(_dispatch(), replace(RUN, runs_on=["ours }}"]))


async def test_a_gradings_token_reads_its_own_submission_and_no_other_until_dropped(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    rows = [_dispatch(submission=1), _dispatch(submission=2), _dispatch(save=True)]
    runs = [await adapters.grading.start(row, RUN) for row in rows]
    tokens = [json.loads(machines.pipelines[run].text)["submission_token"] for run in runs[:2]]
    repo = f"acme/{CONTESTANT.submission_repo('islands')}"

    assert machines.reads(tokens[0], repo)
    assert machines.reads(tokens[1], repo)
    assert tokens[0] != tokens[1]
    assert not machines.reads(tokens[0], f"acme/{ISLANDS.repo}")
    assert sorted(await adapters.grading.token_holders()) == sorted(row.grading for row in rows[:2])

    await adapters.grading.drop_token(rows[0].grading)
    await adapters.grading.drop_token(rows[0].grading)

    assert not machines.reads(tokens[0], repo)
    assert machines.reads(tokens[1], repo)
    assert await adapters.grading.token_holders() == [rows[1].grading]


async def test_a_run_waits_begins_and_ends(ci: tuple[Ci, Machines], clock: FakeClock) -> None:
    adapters, machines = ci
    run = await adapters.grading.start(_dispatch(), RUN)

    async def state() -> PipelineState:
        return await adapters.grading.pipeline_state(ISLANDS.id, run)

    assert await state() == PipelineState("waiting", None)
    clock.advance(timedelta(minutes=1))
    machines.begin(run)
    begun = clock.now()
    assert await state() == PipelineState("running", begun)
    clock.advance(timedelta(hours=30))
    assert not (await state()).ended()
    machines.end(run, "failure")
    ended = await state()
    assert ended == PipelineState("failure", begun)
    assert ended.ended()


async def test_a_run_whose_machine_died_is_read_with_its_jobs_and_has_ended(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    run = await adapters.grading.start(_dispatch(), RUN)
    machines.begin(run)

    machines.strand(run)

    stranded = await adapters.grading.pipeline_state(ISLANDS.id, run)
    assert (stranded.status, stranded.jobs) == ("blocked", ("failure", "blocked"))
    assert stranded.ended()


async def test_a_second_start_of_a_grading_cancels_its_first_pipeline_and_no_other(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    row = _dispatch()
    first = await adapters.grading.start(row, RUN)
    other = await adapters.grading.start(_dispatch(submission=2), RUN)
    machines.begin(first)

    second = await adapters.grading.start(row, RUN)

    assert (await adapters.grading.pipeline_state(ISLANDS.id, first)).status == "cancelled"
    assert (await adapters.grading.pipeline_state(ISLANDS.id, other)).status == "waiting"
    given = json.loads(machines.pipelines[second].text)
    assert machines.reads(given["submission_token"], given["submission_repo"])
    assert sorted(await adapters.grading.token_holders()).count(row.grading) == 1


async def test_a_pipeline_is_cancelled_unless_it_has_ended_or_is_another_tasks(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    waiting, going, done, other = [
        await adapters.grading.start(_dispatch(submission=number), RUN) for number in range(1, 5)
    ]
    machines.begin(going)
    machines.begin(done)
    machines.end(done, "success")

    for each in (waiting, going, done, PipelineId("999")):
        await adapters.grading.cancel(ISLANDS.id, each)
    await adapters.grading.cancel(OTHER.id, other)

    assert [
        (await adapters.grading.pipeline_state(ISLANDS.id, each)).status
        for each in (waiting, going, done, other)
    ] == ["cancelled", "cancelled", "success", "waiting"]


def test_a_run_has_ended_once_done_or_stranded() -> None:
    now = datetime(2026, 11, 14, tzinfo=UTC)

    assert not PipelineState("running", now).ended()
    assert not PipelineState("blocked", now).ended()
    assert not PipelineState("blocked", now, ("success", "blocked")).ended()
    assert not PipelineState("blocked", now, ("failure", "running", "blocked")).ended()
    assert PipelineState("blocked", now, ("success", "failure", "blocked", "blocked")).ended()
    for done in ("success", "failure", "cancelled", "skipped"):
        assert PipelineState(done, now).ended()


async def test_a_run_is_read_for_its_own_task_and_a_forgotten_one_is_not_found(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    run = await adapters.grading.start(_dispatch(), RUN)

    with pytest.raises(NotFound):
        await adapters.grading.pipeline_state(OTHER.id, run)
    machines.forget(run)
    with pytest.raises(NotFound):
        await adapters.grading.pipeline_state(ISLANDS.id, run)
    with pytest.raises(NotFound):
        await adapters.grading.artifacts(ISLANDS.id, run)


async def _zip_of(ci: Ci, task: TaskId, artifact: int) -> bytes:
    return b"".join([chunk async for chunk in ci.grading.artifact_zip(task, artifact)])


async def test_a_runs_artifacts_are_listed_and_read_in_chunks(
    ci: tuple[Ci, Machines],
) -> None:
    adapters, machines = ci
    run = await adapters.grading.start(_dispatch(), RUN)
    made = machines.upload(run, "out-solution", b"zipped")
    machines.upload(run, "out-compare", b"zipped too")
    machines.expire(run, "out-compare")

    listed = await adapters.grading.artifacts(ISLANDS.id, run)

    assert [(each.name, each.size, each.expired) for each in listed] == [
        ("out-compare", 10, True),
        ("out-solution", 6, False),
    ]
    assert await _zip_of(adapters, ISLANDS.id, made) == b"zipped"
    with pytest.raises(NotFound):
        await _zip_of(adapters, ISLANDS.id, listed[0].id)
    with pytest.raises(NotFound):
        await _zip_of(adapters, OTHER.id, made)


async def test_the_ci_down_answers_nothing(ci: tuple[Ci, Machines]) -> None:
    adapters, _ = ci
    run = await adapters.grading.start(_dispatch(), RUN)
    adapters.unavailable = True

    with pytest.raises(Unavailable):
        await adapters.grading.pipeline_state(ISLANDS.id, run)
    with pytest.raises(Unavailable):
        await adapters.grading.start(_dispatch(), RUN)
    with pytest.raises(Unavailable):
        await adapters.grading.token_holders()

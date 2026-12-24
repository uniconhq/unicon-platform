"""The Forgejo CI adapter's calls on the wire: a run dispatched at the
publication's tag, a grading given a token of its own that reads that submission's
repo alone, and the run and its artifacts read back as the platform, every page of them.
"""

import json
import uuid

import pytest

from tests.adapters.ci.fake_forgejo import ADMIN, FakeForgejo
from unicon.adapters import http
from unicon.adapters.ci.forgejo import TOKEN_PREFIX, TOKEN_SCOPES
from unicon.adapters.ids import TaskRef, WorkspaceRef, publication_id, submission_id
from unicon.domain.errors import Rejected
from unicon.domain.grading import (
    DISPATCH_INPUT_MAX,
    GRADE_FILE,
    SCORE_FILE,
    Dispatch,
    PipelineInput,
    PipelineState,
)
from unicon.domain.ids import OrgId, VersionId
from unicon.domain.names import ContestantOwner
from unicon.testing import EXEC_IMAGE, FakeClock

ISLANDS = TaskRef("acme", "spring", "islands")
CONTESTANT = WorkspaceRef("acme", "spring", ContestantOwner(uuid.UUID(int=1)))
RUN = PipelineInput(["r1"], ["small"], {"exec-mean": 5}, {"exec-mean": 256}, EXEC_IMAGE)


def _score(results: str) -> Dispatch:
    return Dispatch(
        grading=uuid.uuid4(),
        org=OrgId("acme"),
        publication=publication_id(ISLANDS, 3),
        workflow=SCORE_FILE,
        submission=None,
        submission_version=None,
        results=results,
    )


def _grading(number: int) -> Dispatch:
    return Dispatch(
        grading=uuid.uuid4(),
        org=OrgId("acme"),
        publication=publication_id(ISLANDS, 3),
        workflow=GRADE_FILE,
        submission=submission_id(CONTESTANT, ISLANDS.task, number),
        submission_version=VersionId("c" * 40),
    )


async def test_a_grading_reads_its_own_submission_with_a_token_of_its_own(
    clock: FakeClock,
) -> None:
    forgejo = FakeForgejo(clock)
    row = _grading(1)

    run = await forgejo.grading.start(row, RUN)

    given = json.loads(forgejo.pipelines[run].text)
    repo = f"acme/{CONTESTANT.submission_repo(ISLANDS.task)}"
    assert (given["submission_repo"], given["submission_commit"]) == (repo, "c" * 40)
    assert forgejo.reads(given["submission_token"], repo)
    assert not forgejo.reads(given["submission_token"], f"acme/{ISLANDS.repo}")
    (minted,) = forgejo.tokens
    assert minted["name"] == f"{TOKEN_PREFIX}{row.grading}"
    assert minted["scopes"] == TOKEN_SCOPES


async def test_another_grading_gets_another_token(clock: FakeClock) -> None:
    forgejo = FakeForgejo(clock)
    first = await forgejo.grading.start(_grading(1), RUN)
    second = await forgejo.grading.start(_grading(2), RUN)

    tokens = [
        json.loads(forgejo.pipelines[run].text)["submission_token"] for run in (first, second)
    ]

    assert tokens[0] != tokens[1]
    assert len(forgejo.tokens) == 2


async def test_a_start_after_one_that_left_its_token_gives_a_new_one(clock: FakeClock) -> None:
    forgejo = FakeForgejo(clock)
    row = _grading(1)
    await forgejo.grading.start(row, RUN)
    [left] = forgejo.tokens

    again = await forgejo.grading.start(row, RUN)

    [token] = forgejo.tokens
    given = json.loads(forgejo.pipelines[again].text)["submission_token"]
    assert given == token["sha1"] != left["sha1"]


async def test_a_gradings_token_is_listed_by_its_grading_and_deleted_by_it(
    clock: FakeClock,
) -> None:
    forgejo = FakeForgejo(clock)
    rows = [_grading(1), _grading(2)]
    for row in rows:
        await forgejo.grading.start(row, RUN)

    assert await forgejo.grading.token_holders() == [row.grading for row in rows]

    await forgejo.grading.drop_token(rows[0].grading)
    await forgejo.grading.drop_token(rows[0].grading)

    assert await forgejo.grading.token_holders() == [rows[1].grading]
    dropped = [r for r in forgejo.seen if r.method == "DELETE"]
    assert dropped[0].url.path.endswith(f"/tokens/{TOKEN_PREFIX}{rows[0].grading}")


async def test_a_score_run_is_dispatched_at_the_tag_by_the_platform_with_its_link(
    clock: FakeClock,
) -> None:
    forgejo = FakeForgejo(clock)

    run = await forgejo.grading.start(_score("http://objects.test/runs.json"), RUN)

    held = forgejo.pipelines[run]
    assert (held.repo, held.workflow, held.ref) == (
        f"acme/{ISLANDS.repo}",
        SCORE_FILE,
        "published/3",
    )
    given = json.loads(held.text)
    assert (given["submission_repo"], given["submission_token"]) == ("", "")
    assert forgejo.tokens == []
    assert held.results == "http://objects.test/runs.json"
    dispatched = next(r for r in forgejo.seen if r.url.path.endswith("/dispatches"))
    assert dispatched.headers["Authorization"] == f"token {ADMIN}"
    assert json.loads(dispatched.content)["return_run_info"] is True
    with pytest.raises(Rejected):
        await forgejo.grading.start(_score("x" * (DISPATCH_INPUT_MAX + 1)), RUN)


async def test_a_run_is_read_as_the_platform(clock: FakeClock) -> None:
    forgejo = FakeForgejo(clock)
    run = await forgejo.grading.start(_score("http://objects.test/runs.json"), RUN)

    assert await forgejo.grading.pipeline_state(ISLANDS.id, run) == PipelineState("waiting", None)
    read = [r for r in forgejo.seen if r.method == "GET"]
    assert {r.headers["Authorization"] for r in read} == {f"token {ADMIN}"}


async def test_a_stuck_run_whose_jobs_are_not_found_is_read_without_them(
    clock: FakeClock,
) -> None:
    forgejo = FakeForgejo(clock)
    run = await forgejo.grading.start(_score("http://objects.test/runs.json"), RUN)
    forgejo.begin(run)
    forgejo.strand(run)
    forgejo.pipelines[run].jobs_gone = True

    read = await forgejo.grading.pipeline_state(ISLANDS.id, run)

    assert (read.status, read.jobs) == ("blocked", ())
    assert not read.ended()


async def test_a_job_listed_without_a_status_is_read_as_none_known(clock: FakeClock) -> None:
    forgejo = FakeForgejo(clock)
    run = await forgejo.grading.start(_score("http://objects.test/runs.json"), RUN)
    forgejo.begin(run)
    forgejo.strand(run)
    forgejo.pipelines[run].jobs = ["failure", None]

    read = await forgejo.grading.pipeline_state(ISLANDS.id, run)

    assert read.jobs == ("failure", "")
    assert not read.ended()


async def test_every_page_of_a_runs_artifacts_is_read_newest_first(clock: FakeClock) -> None:
    forgejo = FakeForgejo(clock)
    run = await forgejo.grading.start(_score("http://objects.test/runs.json"), RUN)
    made = [forgejo.upload(run, f"out-{index:02d}", b"zipped") for index in range(55)]

    listed = await forgejo.grading.artifacts(ISLANDS.id, run)

    assert [each.id for each in listed] == made[::-1]


async def test_a_run_whose_artifacts_do_not_end_is_refused_and_not_asked_for_again(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http, "MAX_PAGES", 1)
    forgejo = FakeForgejo(clock)
    run = await forgejo.grading.start(_score("http://objects.test/runs.json"), RUN)
    for index in range(55):
        forgejo.upload(run, f"out-{index:02d}", b"zipped")

    with pytest.raises(Rejected, match="did not end within 1 pages"):
        await forgejo.grading.artifacts(ISLANDS.id, run)

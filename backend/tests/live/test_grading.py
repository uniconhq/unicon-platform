"""The Forgejo CI adapter against a real Forgejo. The run's job runs when
`UNICON_LIVE_RUNS_ON` names a live runner's labels, such as `mem-1gb,ours`, and
`UNICON_LIVE_EXEC_IMAGE` exec's image by digest.
"""

import asyncio
import base64
import json
import os
import tempfile
import uuid
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest

from tests.live.conftest import ADMIN_TOKEN, LIVE, URL, delete_org, platform_account
from unicon.adapters.ci import forgejo
from unicon.adapters.ci.forgejo import ForgejoCi, ForgejoGrading
from unicon.adapters.forgejo_http import ForgejoAuth, Http
from unicon.adapters.http import new_client
from unicon.adapters.ids import TaskRef, WorkspaceRef, publication_id, submission_id
from unicon.domain.ci_files.task_file import CONCURRENCY
from unicon.domain.grading import GRADE_FILE, Dispatch, PipelineInput
from unicon.domain.ids import OrgId, PipelineId, VersionId
from unicon.domain.names import ContestantOwner
from unicon.domain.step_artifact import open_upload, read_artifact, zip_cap
from unicon.services.grading.read_artifacts import download

RUNS_ON = [label for label in os.environ.get("UNICON_LIVE_RUNS_ON", "").split(",") if label]
EXEC_IMAGE = os.environ.get("UNICON_LIVE_EXEC_IMAGE", "")

pytestmark = LIVE

GRADE = """\
on:
  workflow_dispatch:
    inputs:
      run: {type: string, required: true}
jobs:
  solution:
    runs-on: ${{ fromJSON(inputs.run).runs_on }}
    steps:
      - uses: actions/checkout@main
        with: {path: step/in}
      - uses: actions/checkout@main
        with:
          repository: ${{ fromJSON(inputs.run).submission_repo }}
          ref: ${{ fromJSON(inputs.run).submission_commit }}
          token: ${{ fromJSON(inputs.run).submission_token }}
          path: step/sub
      - run: |
          mkdir -p step/out/out && cp step/in/answer.txt step/sub/code.txt step/out/out/
          echo '{"schema_version": 6, "outputs": {"outcome": "accepted"}}' > step/out/outputs.json
      - uses: forgejo/upload-artifact@main
        with: {name: out-solution, path: step/out}
"""
FILE = GRADE + f"concurrency: {json.dumps(CONCURRENCY)}\n"


def _files(admin: httpx.Client, org: str, repo: str, files: dict[str, str]) -> str:
    """The repo made with `files` on `main`; the commit they are in."""
    made = admin.post(
        f"/api/v1/orgs/{org}/repos",
        json={"name": repo, "private": True, "auto_init": True, "default_branch": "main"},
    )
    assert made.status_code == 201, made.text
    made = admin.post(
        f"/api/v1/repos/{org}/{repo}/contents",
        json={
            "branch": "main",
            "message": "Files",
            "files": [
                {
                    "operation": "create",
                    "path": path,
                    "content": base64.b64encode(text.encode()).decode(),
                }
                for path, text in files.items()
            ],
        },
    )
    assert made.status_code == 201, made.text
    return str(made.json()["commit"]["sha"])


@pytest.fixture(scope="module")
def task(admin: httpx.Client, stamp: str) -> Iterator[tuple[TaskRef, WorkspaceRef, str]]:
    """A task repo whose grading file is tagged `published/1`, and a
    contestant's submission of it with its commit.
    """
    ref = TaskRef(f"live-ci-{stamp}", "spring", "echo")
    workspace = WorkspaceRef(ref.org, ref.contest, ContestantOwner(uuid.uuid4()))
    made = admin.post("/api/v1/orgs", json={"username": ref.org, "visibility": "private"})
    assert made.status_code == 201, made.text
    _files(admin, ref.org, ref.repo, {f".forgejo/workflows/{GRADE_FILE}": FILE, "answer.txt": "42"})
    turned_on = admin.patch(f"/api/v1/repos/{ref.org}/{ref.repo}", json={"has_actions": True})
    assert turned_on.status_code == 200, turned_on.text
    made = admin.post(
        f"/api/v1/repos/{ref.org}/{ref.repo}/tags",
        json={"tag_name": "published/1", "target": "main"},
    )
    assert made.status_code == 201, made.text
    commit = _files(admin, ref.org, workspace.submission_repo(ref.task), {"code.txt": "print(42)"})
    yield ref, workspace, commit
    delete_org(admin, ref.org)


TOKENS = "live-grading-"
"""No prefix the platform's own backend knows, whose sweep would delete the
token of a grading it has no row for."""


@pytest.fixture
async def grading(
    admin: httpx.Client, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[ForgejoGrading]:
    monkeypatch.setattr(forgejo, "TOKEN_PREFIX", TOKENS)
    assert URL and ADMIN_TOKEN
    client = Http(new_client(URL), ForgejoAuth(ADMIN_TOKEN))
    try:
        yield ForgejoCi(client, platform_account=platform_account(admin)).grading
    finally:
        await client.aclose()


def _dispatch(task: tuple[TaskRef, WorkspaceRef, str]) -> Dispatch:
    ref, workspace, commit = task
    return Dispatch(
        grading=uuid.uuid4(),
        org=OrgId(ref.org),
        publication=publication_id(ref, 1),
        workflow=GRADE_FILE,
        submission=submission_id(workspace, ref.task, 1),
        submission_version=VersionId(commit),
    )


async def test_a_gradings_token_reads_its_submission_alone_until_it_is_deleted(
    admin: httpx.Client,
    task: tuple[TaskRef, WorkspaceRef, str],
    grading: ForgejoGrading,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ref, workspace, _ = task
    given: list[str] = []
    text = PipelineInput.text

    def kept(self: PipelineInput, row: uuid.UUID, repo: str, commit: str, token: str) -> str:
        made = text(self, row, repo, commit, token)
        given.append(made)
        return made

    monkeypatch.setattr(PipelineInput, "text", kept)
    row = _dispatch(task)
    # No runner has this label, so the run waits.
    await grading.start(row, PipelineInput(["r1"], ["nowhere"], {}, {}, EXEC_IMAGE))

    token = json.loads(given[0])["submission_token"]
    submission = f"/api/v1/repos/{ref.org}/{workspace.submission_repo(ref.task)}"
    as_token = {"Authorization": f"token {token}"}
    assert httpx.get(f"{URL}{submission}", headers=as_token).status_code == 200
    assert httpx.get(f"{URL}/api/v1/repos/{ref.org}/{ref.repo}", headers=as_token).status_code in (
        403,
        404,
    )
    assert row.grading in await grading.token_holders()
    listed = admin.get(f"/api/v1/users/{platform_account(admin)}/tokens").json()
    assert f"{TOKENS}{row.grading}" in [each["name"] for each in listed]

    await grading.drop_token(row.grading)
    await grading.drop_token(row.grading)

    assert row.grading not in await grading.token_holders()
    assert httpx.get(f"{URL}{submission}", headers=as_token).status_code == 401


async def test_a_grading_started_again_gets_a_new_token_and_its_first_pipeline_is_cancelled(
    task: tuple[TaskRef, WorkspaceRef, str], grading: ForgejoGrading
) -> None:
    """The first start's token is still there, as after an answer that was
    lost, and its pipeline waits for a machine nothing is."""
    ref, _, _ = task
    row = _dispatch(task)
    nowhere = PipelineInput(["r1"], ["nowhere"], {}, {}, EXEC_IMAGE)
    first = await grading.start(row, nowhere)

    second = await grading.start(row, nowhere)

    assert first != second
    assert (await grading.token_holders()).count(row.grading) == 1
    assert (await grading.pipeline_state(ref.id, first)).status == "cancelled"
    assert not (await grading.pipeline_state(ref.id, second)).ended()
    for each in (second, second, PipelineId("999999999")):
        await grading.cancel(ref.id, each)
    ended = await grading.pipeline_state(ref.id, second)
    await grading.drop_token(row.grading)
    assert (ended.status, ended.started) == ("cancelled", None)


@pytest.mark.skipif(not (RUNS_ON and EXEC_IMAGE), reason="no live runner named")
async def test_a_run_lands_on_its_exec_runner_reads_its_submission_and_is_read_back(
    admin: httpx.Client, task: tuple[TaskRef, WorkspaceRef, str], grading: ForgejoGrading
) -> None:
    ref, _, _ = task
    row = _dispatch(task)

    run = await grading.start(
        row,
        PipelineInput(["r1"], RUNS_ON, {"solution": 5}, {"solution": 256}, EXEC_IMAGE),
    )

    state = await grading.pipeline_state(ref.id, run)
    for _ in range(300):
        if state.ended():
            break
        await asyncio.sleep(1)
        state = await grading.pipeline_state(ref.id, run)
    await grading.drop_token(row.grading)
    assert state.status == "success"
    jobs = admin.get(f"/api/v1/repos/{ref.org}/{ref.repo}/actions/runs/{run}/jobs").json()
    assert [(job["name"], job["runs_on"]) for job in jobs] == [("solution", RUNS_ON)]
    (artifact,) = await grading.artifacts(ref.id, run)
    assert (artifact.name, artifact.expired) == ("out-solution", False)
    with tempfile.TemporaryFile() as file, tempfile.NamedTemporaryFile() as unpacked:
        await download(grading.artifact_zip(ref.id, artifact.id), zip_cap(1, 2, None), file)
        file.seek(0)
        found = read_artifact(file, unpacked, output_mb=1, items=2, ceiling=None)
        unpacked.flush()
        assert found.outputs == {"schema_version": 6, "outputs": {"outcome": "accepted"}}
        assert open_upload(unpacked.name, found.files["out/answer.txt"]).read() == b"42"
        assert open_upload(unpacked.name, found.files["out/code.txt"]).read() == b"print(42)"

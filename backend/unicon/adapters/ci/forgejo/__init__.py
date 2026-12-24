"""The CI's areas over Forgejo Actions: a task's pipeline dispatched at its
publication's tag, the pipeline and its artifacts read back, all as the
platform, each grading's token, and the runners that are the grading
machines, the instance's for the platform's own and each org's for its
own. Each call is a few lines on the client the git host's adapter shares.

A grading's token is a `read:repository` token of the platform's account
limited to the submission's one repo, made and deleted on Forgejo's admin
route: the account's own asks for its password.
"""

import contextlib
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime

from unicon.adapters.forgejo_http import Http
from unicon.adapters.http import Endless, json_of, list_of, segment
from unicon.adapters.ids import (
    PUBLISHED_PREFIX,
    parse_publication,
    parse_submission,
    parse_task,
    pipeline_ended,
)
from unicon.domain.errors import NotFound, Rejected
from unicon.domain.grading import (
    BLOCKED,
    DISPATCH_INPUT_MAX,
    Artifact,
    Dispatch,
    PipelineEnded,
    PipelineInput,
    PipelineState,
)
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import OrgId, PipelineId, TaskId
from unicon.domain.machines import Machine, Registration

TOKEN_PREFIX = "grading-"
TOKEN_SCOPES = ["read:repository"]
TOKEN_NAME_TAKEN = "name has been used already"


class ForgejoCi:
    def __init__(self, http: Http, *, platform_account: str, bulk: Http | None = None) -> None:
        """`bulk` is the client artifact downloads go over, `http` when none
        is given."""
        self.grading = ForgejoGrading(http, platform_account=platform_account, bulk=bulk)
        self.machines = ForgejoMachines(http)

    async def aclose(self) -> None:
        """The client is closed by whoever built it."""


class ForgejoGrading:
    def __init__(self, http: Http, *, platform_account: str, bulk: Http | None = None) -> None:
        self._http = http
        self._bulk = bulk or http
        self._tokens = f"/api/v1/admin/users/{segment(platform_account)}/tokens"

    async def start(self, row: Dispatch, run: PipelineInput) -> PipelineId:
        repo, commit, token = "", "", ""
        if row.submission is not None and row.submission_version is not None:
            workspace, name, _ = parse_submission(row.submission)
            repo = f"{workspace.org}/{workspace.submission_repo(name)}"
            commit = str(row.submission_version)
            token = await self._token(row.grading, workspace.org, workspace.submission_repo(name))
        try:
            inputs = {"run": run.text(row.grading, repo, commit, token)}
        except ValueError as exc:
            raise Rejected(str(exc)) from None
        if row.results is not None:
            if len(row.results.encode()) > DISPATCH_INPUT_MAX:
                raise Rejected(f"the results link is over {DISPATCH_INPUT_MAX} bytes")
            inputs["results"] = row.results
        task, number = parse_publication(row.publication)
        made = json_of(
            await self._http.call(
                PLATFORM,
                "POST",
                f"/api/v1/repos/{segment(task.org)}/{segment(task.repo)}/actions/workflows/"
                f"{segment(row.workflow)}/dispatches",
                json={
                    "ref": f"{PUBLISHED_PREFIX}{number}",
                    "inputs": inputs,
                    "return_run_info": True,
                },
            )
        )
        if not isinstance(made.get("id"), int):
            raise Rejected("the CI answered without a run")
        return PipelineId(str(made["id"]))

    async def cancel(self, task: TaskId, pipeline: PipelineId) -> None:
        with contextlib.suppress(NotFound):
            await self._http.call(PLATFORM, "POST", f"{self._pipeline(task, pipeline)}/cancel")

    def read_event(self, kind: str, body: bytes) -> PipelineEnded | None:
        return pipeline_ended(kind, body)

    async def token_holders(self) -> list[uuid.UUID]:
        names = [str(token["name"]) for token in await self._http.get_all(PLATFORM, self._tokens)]
        return [
            uuid.UUID(name.removeprefix(TOKEN_PREFIX))
            for name in names
            if name.startswith(TOKEN_PREFIX)
        ]

    async def drop_token(self, grading: uuid.UUID) -> None:
        with contextlib.suppress(NotFound):
            await self._http.call(PLATFORM, "DELETE", f"{self._tokens}/{TOKEN_PREFIX}{grading}")

    async def pipeline_state(self, task: TaskId, pipeline: PipelineId) -> PipelineState:
        found = json_of(await self._http.call(PLATFORM, "GET", self._pipeline(task, pipeline)))
        started = found.get("started")
        status = str(found["status"])
        jobs: tuple[str, ...] = ()
        if status == BLOCKED:
            jobs = await self._jobs(task, pipeline)
        return PipelineState(
            status, None if started is None else datetime.fromisoformat(started), jobs
        )

    async def _jobs(self, task: TaskId, pipeline: PipelineId) -> tuple[str, ...]:
        """The statuses of the pipeline's jobs, Forgejo listing every one on
        one page; none when it does not find them, so the pipeline reads as
        not ended rather than gone, and a job of no status as an empty one."""
        jobs = f"{self._pipeline(task, pipeline)}/jobs"
        try:
            listed = list_of(await self._http.call(PLATFORM, "GET", jobs))
        except NotFound:
            return ()
        return tuple(str(job.get("status") or "") for job in listed)

    async def artifacts(self, task: TaskId, pipeline: PipelineId) -> list[Artifact]:
        try:
            listed = await self._http.get_all(
                PLATFORM, f"{self._pipeline(task, pipeline)}/artifacts"
            )
        except Endless as exc:
            # A job may upload without end, and asking again finds as many.
            raise Rejected(str(exc)) from None
        return [
            Artifact(each["id"], each["name"], each["size_in_bytes"], each["expired"])
            for each in listed
        ]

    def artifact_zip(self, task: TaskId, artifact: int) -> AsyncGenerator[bytes]:
        return self._bulk.stream(PLATFORM, f"{self._repo(task)}/actions/artifacts/{artifact}/zip")

    async def _token(self, grading: uuid.UUID, owner: str, repo: str) -> str:
        """The grading's token, named by it and limited to `owner/repo`. One
        an earlier start of the grading left is dropped first: Forgejo refuses
        a second of the same name, and never shows the first again."""
        try:
            return await self._mint(grading, owner, repo)
        except Rejected as refused:
            if TOKEN_NAME_TAKEN not in str(refused):
                raise
        await self.drop_token(grading)
        return await self._mint(grading, owner, repo)

    async def _mint(self, grading: uuid.UUID, owner: str, repo: str) -> str:
        minted = await self._http.call(
            PLATFORM,
            "POST",
            self._tokens,
            json={
                "name": f"{TOKEN_PREFIX}{grading}",
                "scopes": TOKEN_SCOPES,
                "repositories": [{"owner": owner, "name": repo}],
            },
        )
        return str(json_of(minted)["sha1"])

    def _repo(self, task: TaskId) -> str:
        found = parse_task(task)
        return f"/api/v1/repos/{segment(found.org)}/{segment(found.repo)}"

    def _pipeline(self, task: TaskId, pipeline: PipelineId) -> str:
        return f"{self._repo(task)}/actions/runs/{segment(pipeline)}"


class ForgejoMachines:
    def __init__(self, http: Http) -> None:
        self._http = http

    async def of(self, org: OrgId | None) -> list[Machine]:
        return [
            Machine(
                each["id"],
                each["name"],
                each["status"] != "offline",
                frozenset(each["labels"] or ()),
            )
            for each in await self._http.get_all(PLATFORM, _runners(org))
        ]

    async def create(self, org: OrgId | None, name: str) -> Registration:
        made = json_of(await self._http.call(PLATFORM, "POST", _runners(org), json={"name": name}))
        return Registration(made["id"], str(made["uuid"]), str(made["token"]))

    async def delete(self, org: OrgId | None, machine: int) -> None:
        await self._http.call(PLATFORM, "DELETE", f"{_runners(org)}/{machine}")


def _runners(org: OrgId | None) -> str:
    if org is None:
        return "/api/v1/admin/actions/runners"
    return f"/api/v1/orgs/{segment(org)}/actions/runners"

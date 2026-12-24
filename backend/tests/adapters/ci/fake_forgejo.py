"""Forgejo's Actions API in memory, answering each call the CI adapter makes
over a mock transport, with the controls the in-memory CI has.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from unicon.adapters import http
from unicon.adapters.ci.forgejo import ForgejoCi
from unicon.adapters.forgejo_http import ForgejoAuth
from unicon.domain.clock import Clock
from unicon.domain.ids import PipelineId

ADMIN = "admin"
PLATFORM_ACCOUNT = "unicon-backend"
URL = "http://forgejo.test"

TOKENS = re.compile(rf"/api/v1/admin/users/{PLATFORM_ACCOUNT}/tokens(?:/([^/]+))?")
DISPATCH = re.compile(r"/api/v1/repos/([^/]+/[^/]+)/actions/workflows/([^/]+)/dispatches")
RUN = re.compile(r"/api/v1/repos/([^/]+/[^/]+)/actions/runs/(\d+)(/artifacts|/jobs|/cancel)?")
DONE = {"success", "failure", "cancelled", "skipped"}
ZIP = re.compile(r"/api/v1/repos/([^/]+/[^/]+)/actions/artifacts/(\d+)/zip")
RUNNERS = re.compile(r"/api/v1/(?:admin|orgs/([^/]+))/actions/runners(?:/(\d+))?")


@dataclass
class HeldRun:
    repo: str
    workflow: str
    ref: str
    text: str
    results: str | None
    number: int
    status: str = "waiting"
    started: datetime | None = None
    jobs: list[str | None] = field(default_factory=lambda: ["waiting"])
    jobs_gone: bool = False
    gone: bool = False
    artifacts: dict[int, tuple[str, bytes, bool]] = field(default_factory=dict)


class FakeForgejo:
    def __init__(self, clock: Clock) -> None:
        self.pipelines: dict[PipelineId, HeldRun] = {}
        self.tokens: list[dict[str, Any]] = []
        self.runners: dict[int, dict[str, Any]] = {}
        self.unavailable = False
        self.seen: list[httpx.Request] = []
        self._clock = clock
        self._ids = 0
        client = httpx.AsyncClient(base_url=URL, transport=httpx.MockTransport(self.handle))
        self.ci = ForgejoCi(
            http.Http(client, ForgejoAuth(ADMIN), backoff_seconds=0),
            platform_account=PLATFORM_ACCOUNT,
        )
        self.grading = self.ci.grading
        self.machines = self.ci.machines

    def declare(self, machine: int, labels: list[str]) -> None:
        """The runner `machine` starts, declaring `labels`."""
        self.runners[machine] |= {"labels": labels, "status": "idle"}

    def reads(self, token: str, repo: str) -> bool:
        return any(
            each["sha1"] == token and repo in [held["full_name"] for held in each["repositories"]]
            for each in self.tokens
        )

    def begin(self, run: PipelineId) -> None:
        found = self.pipelines[run]
        found.status = "running"
        found.started = self._clock.now()
        found.jobs = ["running"]

    def end(self, run: PipelineId, status: str = "success") -> None:
        found = self.pipelines[run]
        found.status = status
        found.jobs = [status]

    def strand(self, run: PipelineId) -> None:
        found = self.pipelines[run]
        found.status = "blocked"
        found.jobs = ["failure", "blocked"]

    def forget(self, run: PipelineId) -> None:
        self.pipelines[run].gone = True

    def upload(self, run: PipelineId, name: str, content: bytes) -> int:
        made = self._next()
        self.pipelines[run].artifacts[made] = (name, content, False)
        return made

    def expire(self, run: PipelineId, name: str) -> None:
        found = self.pipelines[run].artifacts
        for key, (each, content, _) in list(found.items()):
            if each == name:
                found[key] = (each, content, True)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.unavailable:
            return httpx.Response(503)
        path, method = request.url.path, request.method
        if request.headers.get("Authorization") != f"token {ADMIN}":
            return httpx.Response(401)
        if found := TOKENS.fullmatch(path):
            return self._tokens(request, found[1])
        if (found := DISPATCH.fullmatch(path)) and method == "POST":
            return self._dispatch(found[1], found[2], json.loads(request.content))
        if found := RUN.fullmatch(path):
            held = self.pipelines.get(PipelineId(found[2]))
            if held is None or held.gone or held.repo != found[1]:
                return _missing()
            if found[3] == "/cancel":
                if held.status not in DONE:
                    self.end(PipelineId(found[2]), "cancelled")
                return httpx.Response(204)
            if found[3] == "/jobs":
                if held.jobs_gone:
                    return _missing()
                return httpx.Response(
                    200,
                    json=[
                        {"name": f"j{n}"} | ({} if job is None else {"status": job})
                        for n, job in enumerate(held.jobs)
                    ],
                )
            if found[3]:
                return httpx.Response(200, json=_page(request, self._listed(held)))
            return httpx.Response(200, json=self._run(PipelineId(found[2]), held))
        if found := ZIP.fullmatch(path):
            return self._zip(found[1], int(found[2]))
        if found := RUNNERS.fullmatch(path):
            return self._runners(request, found[1], found[2])
        return _missing()

    def _runners(
        self, request: httpx.Request, org: str | None, machine: str | None
    ) -> httpx.Response:
        if machine is not None:
            held = self.runners.get(int(machine))
            if held is None or held["owner"] != org or request.method != "DELETE":
                return _missing()
            del self.runners[int(machine)]
            return httpx.Response(204)
        if request.method == "POST":
            made = self._next()
            self.runners[made] = {
                "owner": org,
                "name": json.loads(request.content)["name"],
                "status": "offline",
                "labels": None,
            }
            return httpx.Response(
                201, json={"id": made, "uuid": f"uuid-{made}", "token": f"t{made}"}
            )
        listed = [
            {"id": key, "name": held["name"], "status": held["status"], "labels": held["labels"]}
            for key, held in self.runners.items()
            if held["owner"] == org
        ]
        return httpx.Response(200, json=_page(request, listed))

    def _tokens(self, request: httpx.Request, name: str | None) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=_page(request, self.tokens))
        if request.method == "DELETE":
            if not any(each["name"] == name for each in self.tokens):
                return _missing()
            self.tokens[:] = [each for each in self.tokens if each["name"] != name]
            return httpx.Response(204)
        made = json.loads(request.content)
        if any(each["name"] == made["name"] for each in self.tokens):
            return httpx.Response(400, json={"message": "access token name has been used already"})
        minted = {
            "id": self._next(),
            "name": made["name"],
            "scopes": made["scopes"],
            "repositories": [
                {**each, "full_name": f"{each['owner']}/{each['name']}"}
                for each in made.get("repositories", [])
            ],
            "sha1": f"token-{len(self.seen)}",
        }
        self.tokens.append(minted)
        return httpx.Response(201, json=minted)

    def _dispatch(self, repo: str, workflow: str, body: dict[str, Any]) -> httpx.Response:
        number = 1 + sum(1 for held in self.pipelines.values() if held.repo == repo)
        made = PipelineId(str(self._next()))
        inputs = body["inputs"]
        line = json.loads(inputs["run"])["line"]
        for held in self.pipelines.values():
            same = held.repo == repo and json.loads(held.text)["line"] == line
            if same and held.status not in DONE:
                held.status = "cancelled"
                held.jobs = ["cancelled"]
        self.pipelines[made] = HeldRun(
            repo, workflow, body["ref"], inputs["run"], inputs.get("results"), number
        )
        return httpx.Response(201, json={"id": int(made), "run_number": number, "jobs": []})

    def _zip(self, repo: str, artifact: int) -> httpx.Response:
        found = self._artifact(artifact)
        if found is None or found[0] != repo or found[1]:
            return _missing()
        return httpx.Response(200, content=found[2])

    def _artifact(self, artifact: int) -> tuple[str, bool, bytes] | None:
        for held in self.pipelines.values():
            if not held.gone and artifact in held.artifacts:
                _, content, expired = held.artifacts[artifact]
                return held.repo, expired, content
        return None

    def _run(self, run: PipelineId, held: HeldRun) -> dict[str, Any]:
        return {
            "id": int(run),
            "run_number": held.number,
            "status": held.status,
            "started": None if held.started is None else _when(held.started),
        }

    def _listed(self, held: HeldRun) -> list[dict[str, Any]]:
        return [
            {"id": key, "name": name, "size_in_bytes": len(content), "expired": expired}
            for key, (name, content, expired) in reversed(held.artifacts.items())
        ]

    def _next(self) -> int:
        self._ids += 1
        return self._ids


def _page(request: httpx.Request, listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    limit = min(int(request.url.params.get("limit", 30)), 50)
    page = int(request.url.params.get("page", 1))
    return listed[(page - 1) * limit : page * limit]


def _when(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def _missing() -> httpx.Response:
    return httpx.Response(404, json={"message": "not found"})

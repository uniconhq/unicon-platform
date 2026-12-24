"""The jobs every Forgejo file Unicon builds is made of. A step job fetches
only what its step reads, then runs exec, checks it left no link, and uploads.

Every value in a job is Unicon's: labels, step paths, repo names, shas and
checked names, never text a person typed outside a value's own field.
"""

import re
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from unicon.domain import exact_json
from unicon.domain.environment import LOCK_FILE
from unicon.domain.run_plan import values
from unicon.domain.run_plan.values import FromStep, LockedSet, RunsFile, TaskFile, WorkflowFile

CHECKOUT = "actions/checkout@main"
UPLOAD = "forgejo/upload-artifact@main"
DOWNLOAD = "forgejo/download-artifact@main"
CACHE_VOLUME = "unicon-cache:/cache"
RUN = "fromJSON(inputs.run)"
RUNS_ON = f"${{{{ {RUN}.runs_on }}}}"
CONTAINER = {
    "image": f"${{{{ env.UNICON_EXEC_IMAGE != {RUN}.exec_image && {RUN}.exec_image || '' }}}}",
    "credentials": {"username": "x-access-token", "password": "${{ github.token }}"},
}
"""Exec's image is in the git host's own registry, which a machine reads with
the job's token. A Standard machine's runner sets `UNICON_EXEC_IMAGE` to the
exec it holds, so there the image is empty and the job runs in the runner's
own container."""
PREFIX = "${{ inputs.prefix }}"
OUTPUTS = "step/outputs.json\nstep/out\nstep/skipped"
PORT_ENV = "PORT_"
"""`/` joins a port to a key inside it."""
TYPES_ENV = "TYPES"
SEAL = "find step -path step/in -prune -o -type d -o -type f -links 1 -o -print -exec false {} +"
"""Fails the job on a link, a FIFO or a hard link under `step/` but `step/in`,
since the upload follows links."""
VALUE_MAX = 127 * 1024
"""Linux passes a job at most 128 KiB in one variable (`MAX_ARG_STRLEN`),
its name included."""
VALUE_TOO_LARGE = "This value is over 127 KiB, more than a step can be given in one value."
FILES_TOO_LARGE = (
    "The task's files given to its workflow name over 127 KiB of paths together, more "
    "than one step can check out."
)
JOB_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
LFS_PULL = """\
cd {path}
git config credential.helper \
  '!f() {{ test "$LFS_TOKEN" && echo username=x-access-token && echo "password=$LFS_TOKEN"; }}; f'
git ls-files -z | while IFS= read -r -d '' file; do
  if [ -f "$file" ] && git lfs pointer --check --file "$file"; then
    git lfs smudge -- "$file" < "$file" > .git/smudged || exit 1
    mv .git/smudged "$file"
  fi
done"""
"""Not `git lfs pull`: it lists the whole tree with sizes, which needs blobs
the partial clone lacks and a credential to fetch them."""
_EXPRESSION = re.compile(r"\$\{\{ (\S+) \}\}")
_IN_FOLDER = re.compile(r'\{"folder": (.+)\}')
_NEWLINE = "fromJSON('\"\\n\"')"


def expression(value: str) -> str | None:
    """What a value that is a whole expression reads, such as
    `inputs.code`, one `in_folder` too."""
    held = _IN_FOLDER.fullmatch(value)
    found = _EXPRESSION.fullmatch(value if held is None else held[1])
    return found[1] if found is not None else None


def in_folder(value: str) -> str:
    """A workflow's `folder` input as a step's port takes it: exec puts a
    file the input was given in a folder of its own."""
    return f'{{"folder": {value}}}'


@dataclass(frozen=True, slots=True)
class Repo:
    """A checkout into `step/in/<into>`: of `repository` at `ref`, the task
    at the dispatched commit when both are none, with `token`, the job's
    own when none."""

    into: str
    repository: str | None = None
    ref: str | None = None
    token: str | None = None


@dataclass(frozen=True, slots=True)
class StepJob:
    """A job that runs one step's primitive. In a workflow's `main.yml`,
    `step` is the step's id, under the call's prefix; in a task's own file
    (`own`), its whole path. `files` are the inputs whose value may name
    files, and `repos` the checkouts its literal `workflow` pointers read,
    by pin."""

    step: str
    use: str
    needs: tuple[str, ...]
    cache: bool
    command: tuple[str, ...]
    types: Mapping[str, Any]
    ports: Mapping[str, str]
    files: frozenset[str] = frozenset()
    repos: Mapping[int, Repo] = field(default_factory=dict)
    own: bool = False


@dataclass
class _Fetches:
    task: list[str] = field(default_factory=list)
    task_when: list[str] = field(default_factory=list)
    task_named: bool = False
    submission: list[str] = field(default_factory=lambda: ["/submission.json"])
    submission_when: list[str] = field(default_factory=list)
    pins: dict[int, list[str]] = field(default_factory=dict)
    downloads: list[dict[str, Any]] = field(default_factory=list)

    def download(self, name: str, when: str | None = None) -> None:
        step: dict[str, Any] = {"uses": DOWNLOAD}
        if when is not None:
            step["if"] = when
        step["continue-on-error"] = True
        step["with"] = {"name": name, "path": f"step/in/art/{name}"}
        if step not in self.downloads:
            self.downloads.append(step)


def _fetches(job: StepJob) -> _Fetches:
    found = _Fetches()
    for value in job.ports.values():
        read = expression(value)
        if read is not None:
            given = f"fromJSON({read})"
            found.download(f"out-${{{{ {given}.step }}}}", f"{given}.step")
            found.submission_when.append(f"{given}.contestant")
            if read in job.files:
                found.task.append(f"${{{{ join({given}.task, {_NEWLINE}) }}}}")
                found.task_when.append(f"{given}.task")
                found.submission.append(
                    f"${{{{ {given}.contestant && "
                    f"format('/files/{{0}}/', {given}.contestant) || '' }}}}"
                )
            continue
        match values.read(value):
            case TaskFile(path):
                found.task.append(f"/{path}")
                found.task_named = True
            case LockedSet():
                found.task.append(f"/{LOCK_FILE}")
                found.task_named = True
            case WorkflowFile(path, pin):
                found.pins.setdefault(pin or 0, []).append(f"/{path}")
            case FromStep(step):
                found.download(f"out-{step}")
            case RunsFile():
                found.download("out-fetch")
            case _:
                pass
    return found


def _checkout(into: Repo, lines: Sequence[str], when: str | None = None) -> list[dict[str, Any]]:
    """The checkout, then a pull of its LFS files: none for another repo read
    with the job token, which Forgejo refuses LFS files of any repo but its
    own, as a public repo serves them to anyone. Not by the checkout, whose
    credential git-lfs sends beside the one each download carries, two the
    proxy refuses."""
    public = into.repository is not None and into.token is None
    given: dict[str, Any] = {}
    if into.repository is not None:
        given["repository"] = into.repository
    if into.ref is not None:
        given["ref"] = into.ref
    if into.token is not None:
        given["token"] = into.token
    given |= {
        "path": f"step/in/{into.into}",
        "lfs": False,
        "persist-credentials": False,
        "sparse-checkout-cone-mode": False,
        "sparse-checkout": "\n".join(dict.fromkeys(lines)),
    }
    when_given = {} if when is None else {"if": when}
    pull: dict[str, Any] = {**when_given, "run": LFS_PULL.format(path=f"step/in/{into.into}")}
    if not public:
        pull["env"] = {"LFS_TOKEN": into.token or "${{ github.token }}"}
    return [{"uses": CHECKOUT, **when_given, "with": given}, pull]


def _either(conditions: Sequence[str]) -> str:
    return " || ".join(conditions)


def step_job(job: StepJob) -> dict[str, Any]:
    path = job.step if job.own else PREFIX + job.step
    key = f"'{job.step}'" if job.own else f"format('{{0}}{job.step}', inputs.prefix)"
    minutes = f"${{{{ {RUN}.minutes[{key}] }}}}"
    found: dict[str, Any] = {"name": path}
    if job.needs:
        found["needs"] = list(job.needs)
    found["runs-on"] = RUNS_ON
    found["timeout-minutes"] = minutes
    found["container"] = {**CONTAINER, "volumes": [CACHE_VOLUME]} if job.cache else CONTAINER
    fetches = _fetches(job)
    steps: list[dict[str, Any]] = []
    # An empty list would check the whole repo out, so a list that may come
    # out empty is checked out only when something names a task file.
    if fetches.task:
        when = None if fetches.task_named else _either(fetches.task_when)
        steps += _checkout(Repo("task"), fetches.task, when)
    if fetches.submission_when:
        submission = Repo(
            "submission",
            f"${{{{ {RUN}.submission_repo }}}}",
            f"${{{{ {RUN}.submission_commit }}}}",
            f"${{{{ {RUN}.submission_token }}}}",
        )
        steps += _checkout(submission, fetches.submission, _either(fetches.submission_when))
    for pin, lines in sorted(fetches.pins.items()):
        steps += _checkout(job.repos[pin], lines)
    steps += fetches.downloads
    env = {
        "RUNS": f"${{{{ toJSON({RUN}.runs) }}}}",
        "UNICON_STEP_MEMORY_MB": f"${{{{ {RUN}.memory[{key}] }}}}",
        TYPES_ENV: exact_json.dumps(dict(job.types)),
        **{PORT_ENV + name: value for name, value in job.ports.items()},
    }
    primitive: dict[str, Any] = {"name": job.use} if job.use else {}
    found["steps"] = [
        *steps,
        # A primitive that fails is still sealed and uploaded.
        {
            **primitive,
            "run": shlex.join((*job.command, "step")),
            "continue-on-error": True,
            "env": env,
        },
        {"run": SEAL},
        {
            "uses": UPLOAD,
            "with": {"name": f"out-{path}", "path": OUTPUTS, "if-no-files-found": "ignore"},
        },
    ]
    return found


def job_keys(ids: Sequence[str]) -> list[str]:
    """The id itself when it can be one and is not taken, else its place, so
    a half-done draft still has a key each."""
    keys: list[str] = []
    for index, each in enumerate(ids, start=1):
        keys.append(each if JOB_KEY.fullmatch(each) and each not in keys else f"_{index}")
    return keys

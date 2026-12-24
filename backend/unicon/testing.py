"""What a test needs to run the package: a Postgres of its own, migrated, the
in-memory git host with two users, a clock a test can move, and a setup and a
context over them. Load it as a pytest plugin, with `-p unicon.testing` in the
pytest configuration or `pytest_plugins = ["unicon.testing"]` in a conftest.
`UNICON_TEST_DATABASE_URL` names a server the tests may create databases on;
without it every test that needs one is skipped.

A test calls an action with `ctx` to run it inside the test's unit of work,
or with `setup` to have it open and commit one of its own. The setup files
every org, contest and task a test names under its name, so the ids a test
writes down read as the names it made things with, `acme/spring/sum`; a
deployment files them under random keys. A dependant that calls actions with
neither, as the backend does, asks for `held_setup`, which makes `setup` the
one forge holds for the test and lets go of it afterwards.

A dependant imports `unicon.api` and this module and nothing else of the
package, so this module also re-exports what a dependant's test needs to
arrange the fake.
"""

import base64
import hashlib
import json
import os
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psycopg
import pytest

from unicon.adapters.fakes import FakeAdapters
from unicon.db.migrations import upgrade_to_head
from unicon.db.tables import Contestant, ContestantMember, Grading, Name, metadata
from unicon.domain import exact_json
from unicon.domain.ci_files.jobs import PORT_ENV, TYPES_ENV
from unicon.domain.ci_files.main_file import MAIN_FILE, MainFacts, Use, read_request
from unicon.domain.ci_files.main_file import workflow_files as built_files
from unicon.domain.ci_files.task_file import TaskFacts, build_task
from unicon.domain.clock import FakeClock
from unicon.domain.content import ConflictToken, Edit
from unicon.domain.definitions import STARTER_STATEMENT, STATEMENT_FILE, TASK_FILE
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.ids import ContestId, OrgId, PipelineId, TaskId, VersionId
from unicon.domain.keys import key_from_name, random_key
from unicon.domain.primitives import DECLARATION_FILE, EXEC_DECLARATION, PrimitiveDeclaration
from unicon.domain.run_workflow import RunWorkflowCheck, WorkflowFiles, check_run_workflow
from unicon.domain.workflow_boxes import flatten, placed
from unicon.domain.workflow_definition import VALUES_FILE, RunWorkflow
from unicon.domain.yaml_models import dump_yaml, load_mapping
from unicon.log import JsonFormatter
from unicon.runtime.context import Context
from unicon.runtime.held import hold, release
from unicon.runtime.setup import Setup
from unicon.settings import KEY_BYTES, Settings

if TYPE_CHECKING:
    from unicon.services.access import Organiser
    from unicon.services.tasks.save.records import Draft, Preparing, Published


SERVER_URL_VARIABLE = "UNICON_TEST_DATABASE_URL"
APP_URL = "http://app.test"
EXEC_IMAGE = "ghcr.io/uniconhq/primitive-exec@sha256:" + "0" * 64
STANDARD_IMAGE = "ghcr.io/uniconhq/standard@sha256:" + "0" * 64
FORGEJO_URL = "http://forgejo.test"
CALLBACK_PATH = "/api/v1/auth/callback"
CALLBACK = f"{APP_URL}{CALLBACK_PATH}"

TEST_KEY = base64.urlsafe_b64encode(bytes(KEY_BYTES)).decode().rstrip("=")

TEST_VALUES: dict[str, Any] = {
    "public_url": "http://localhost:8080",
    "database_url": "postgresql+psycopg://unicon:unicon@localhost:5432/unicon",
    "token_encryption_key": TEST_KEY,
    "session_signing_key": TEST_KEY,
    "event_secret": TEST_KEY,
    "git_host": "fake",
    "forgejo_public_url": "http://localhost:3300",
    "exec_image": EXEC_IMAGE,
    "standard_image": STANDARD_IMAGE,
    "make_repos_ahead": False,
    "retry_failed": False,
}


def settings_for_tests(**overrides: Any) -> Settings:
    """A complete configuration against the in-memory adapters that reads
    nothing from the environment. Places are not made ahead and a failed
    grading is not retried, since that work runs beside the test and would
    race what it checks; a test of either turns it on.
    """
    return Settings(**(TEST_VALUES | overrides))


os.environ.setdefault(
    EXEC_DECLARATION, str(Path.cwd().parents[1] / "primitive-exec" / DECLARATION_FILE)
)
# exec's own file, from its checkout beside this repo, so no copy of it can
# fall behind. Tests run from forge/ or backend/.

_FORMATTER = JsonFormatter()

_TESTING_DATA = Path(__file__).parent / "testing_data"
_CLASSIC = _TESTING_DATA / "classic"
CLASSIC_REQUEST = load_mapping("the workflow", (_CLASSIC / "request.yaml").read_bytes())
"""`unicon/classic@v6`'s request."""


def workflow_files(request: bytes | str | dict[str, Any], **files: bytes) -> dict[str, bytes]:
    """A workflow's files for the fake: `main.yml` and the values file built
    from the request, given as YAML or values, with only exec resolved,
    beside `files` by their paths."""
    from unicon.domain.primitives import exec_declaration
    from unicon.domain.run_plan.records import EXEC_USE
    from unicon.services.publications.workflow_boxes import primitive_use

    given = request if isinstance(request, dict) else load_mapping("the workflow", request)
    uses: dict[str, Use] = {EXEC_USE: primitive_use(exec_declaration())}
    return {**built_files(given, MainFacts("", uses)), **files}


CLASSIC = workflow_files(
    CLASSIC_REQUEST,
    **{
        path.relative_to(_CLASSIC).as_posix(): path.read_bytes()
        for path in sorted(_CLASSIC.rglob("*"))
        if path.is_file() and path.name != "request.yaml" and "__pycache__" not in path.parts
    },
)
"""`unicon/classic@v6`'s files, by their paths in the workflow, its
`main.yml` and values file built from its request."""


def check_written(
    workflow: RunWorkflow,
    primitives: Mapping[str, PrimitiveDeclaration],
    files: WorkflowFiles | None,
) -> tuple[RunWorkflow, RunWorkflowCheck]:
    """`workflow`, which holds no box, as a save checks it: the flat
    workflow, its linked steps grouped, and the check, its problems placed
    on the written file."""
    flat = flatten(workflow, {}, {})
    assert not isinstance(flat, list), flat
    found = check_run_workflow(flat.workflow, primitives, files, flat=flat.rewritten)
    return flat.workflow, placed(found, flat) if flat.rewritten else found


async def seed_classic(fake: FakeAdapters) -> None:
    """`unicon/classic@v6` public at the fake, as bootstrap makes it at a
    real git host, so a task's first save finds a workflow its organiser can
    read.
    """
    workflow = await fake.workflows.create_workflow(PLATFORM, "unicon", "classic", CLASSIC)
    await fake.workflows.create_workflow_version(PLATFORM, workflow, "v6")


CLASSIC_TASK = """\
workflow: unicon/classic@v6
inputs:
  code: {contestant: {label: Your solution}}
  language: {contestant: {label: Language, options: [python]}}
  time_limit: 2
  memory_limit: 256
runs:
  - {input: 1.in, answer: 1.ans}
scoring:
  values:
    score:
      block: div
      of:
        - {block: sum, over: {runs: all}, of: {run: [all, score]}}
        - {block: count, over: {runs: all}}
  show:
    always:
      values: [score]
      runs:
        - {of: all, fields: [verdict, score]}
"""


def classic_task(name: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    """A task titled `name` that runs the contestant's Python with
    `unicon/classic@v6` on one test, `1.in`, `1 2`, whose answer, `1.ans`,
    is `3`, scored by its runs' mean score and shown at once, each run
    with its verdict and score; and its files, those two and a placeholder
    statement, so its first save publishes."""
    request = load_mapping(TASK_FILE, f"name: {exact_json.dumps(name)}\n{CLASSIC_TASK}")
    files = {STATEMENT_FILE: STARTER_STATEMENT, "1.in": b"1 2\n", "1.ans": b"3\n"}
    return request, files


async def start_classic(fake: FakeAdapters, task: str, title: str) -> None:
    """The new task of id `task` made `classic_task(title)`, its files built
    as a draft save builds them, written at the fake as the platform. Its
    statement is the starter's already."""
    request, files = classic_task(title)
    built = build_task(request, TaskFacts())
    written = {
        **{path: content for path, content in files.items() if path != STATEMENT_FILE},
        **{path: content for path, content in built.items() if content is not None},
    }
    head = await fake.content.list_files(PLATFORM, TaskId(task))
    await fake.content.save_files(
        PLATFORM,
        TaskId(task),
        written,
        expected={path: head.tokens.get(path) for path in written},
        message="A classic task",
    )


def logged(caplog: pytest.LogCaptureFixture, event: str) -> list[dict[str, Any]]:
    """Every record named `event` that `caplog` holds, as the JSON object the
    package writes it as.
    """
    return [
        json.loads(_FORMATTER.format(record))
        for record in caplog.records
        if record.getMessage() == event
    ]


async def register_contestant(
    setup: Setup,
    contest: ContestId,
    *user_ids: int,
    name: str | None = None,
    status: str = "approved",
    time_extension: timedelta = timedelta(0),
) -> uuid.UUID:
    """Put the users in one new contestant of the contest, named `name`, with
    `status` and its time extension, committed at once, each come in by a
    sign-up that approves straight away; its id.
    """
    async with setup.unit_of_work() as ctx:
        contestant = Contestant(
            id=uuid.uuid4(),
            contest_id=contest,
            name=name,
            status=status,
            registered_at=ctx.now,
            registered_by_user_id=user_ids[0] if user_ids else None,
            time_extension_seconds=int(time_extension.total_seconds()),
        )
        ctx.db.add(contestant)
        for user_id in user_ids:
            ctx.db.add(
                ContestantMember(
                    contestant_id=contestant.id,
                    contest_id=contest,
                    user_id=user_id,
                    status="member",
                    joined_at=ctx.now,
                    way=0,
                    way_kind="signup",
                    approval="auto",
                )
            )
        return contestant.id


@dataclass(frozen=True, slots=True)
class MachineStep:
    """One step of a run: its id, the runs it does, none for a step done
    once, and whether it compiles the contestant's code."""

    step: str
    runs: tuple[str, ...] | None
    compiles: bool


async def machine_steps(setup: Setup, grading: uuid.UUID) -> list[MachineStep]:
    """The steps of the grading's pipeline in the order they run, each with the
    runs it did not skip, as the plan at its publication lays them out."""
    from unicon.services.grading import read_artifacts

    async with setup.unit_of_work() as ctx:
        row = await ctx.db.get(Grading, grading)
        assert row is not None
        plan, _ = await read_artifacts.plan_of(ctx, row)
        skipped = await read_artifacts.skipped_of(ctx, row, plan)
    expected = read_artifacts.expected_steps(plan, row.pipeline, skipped)
    return [
        MachineStep(
            step, None if held.runs is None else tuple(sorted(held.runs)), bool(held.step.compiled)
        )
        for step, held in expected.items()
        if held.runs is None or held.runs
    ]


async def name_places(setup: Setup, *ids: str) -> None:
    """Name each org, contest or task id after its last part, committed at
    once, as a create would have when it filed the thing under its name.
    """
    kinds = {1: "org", 2: "contest", 3: "task"}
    async with setup.unit_of_work() as ctx:
        for place in ids:
            parent, _, name = place.rpartition("/")
            ctx.db.add(Name(id=place, kind=kinds[place.count("/") + 1], parent=parent, name=name))


def _server_url() -> str:
    url = os.environ.get(SERVER_URL_VARIABLE)
    if not url:
        pytest.skip(f"{SERVER_URL_VARIABLE} is not set")
    return url


PLAIN = "sslmode=disable&gssencmode=disable"
"""How the tests connect when the server URL says nothing of it: plainly,
without first asking for TLS and GSS, which a test server refuses at the
cost of a round each, a third of a connection's time. A test opens several
connections, so this is seconds a run."""


def _plain(url: str) -> str:
    return url if "?" in url else f"{url}?{PLAIN}"


def _connect(url: str) -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(
        _plain(url.replace("postgresql+psycopg://", "postgresql://")), autocommit=True
    )


@pytest.fixture
def database_url() -> Iterator[str]:
    """An empty database of its own, dropped when the test ends."""
    server_url = _server_url()
    name = _create(server_url)
    try:
        yield _database(server_url, name)
    finally:
        _drop(server_url, name)


@pytest.fixture(scope="session")
def migrated_template() -> str:
    """A database at the latest migration that this process's databases are
    copied from, since copying one takes a fraction of the time migrating
    one does. It is kept between runs under a name carrying a hash of the
    migrations, so it is built again only once a migration changes, and
    the ones a changed migration left behind are dropped. Each process of a
    parallel run has its own, so none waits on another's.
    """
    server_url = _server_url()
    prefix = f"unicon_template_{_worker()}_"
    name = prefix + _schema_mark()
    with _connect(server_url) as connection:
        # Another run on the same server, with the same process name, may be
        # building it: the second waits, then finds it built.
        connection.execute("SELECT pg_advisory_lock(hashtext(%s))", (prefix,))
        _drop_others(connection, prefix, keep=name)
        if _exists(connection, name):
            return name
        # Built under a name of its own and renamed once migrated, so a run
        # stopped halfway leaves nothing that looks finished.
        building = name + "_building"
        connection.execute(f'DROP DATABASE IF EXISTS "{building}" WITH (FORCE)')
        connection.execute(f'CREATE DATABASE "{building}"')
        upgrade_to_head(_database(server_url, building))
        # A database is renamed or copied only while nothing is connected.
        _disconnect(connection, building)
        connection.execute(f'ALTER DATABASE "{building}" RENAME TO "{name}"')
        connection.execute(f'ALTER DATABASE "{name}" WITH IS_TEMPLATE true')
    return name


@pytest.fixture(scope="session")
def process_database(migrated_template: str) -> Iterator[ProcessDatabase]:
    """This process's database at the latest migration, which every test
    that needs one shares, emptied before the first and after each, and the
    one connection that empties it, open for the run, since opening one
    costs more than the emptying does. Like the template it is kept between
    runs, since dropping a database on Windows waits for a checkpoint.
    """
    server_url = _server_url()
    prefix = f"unicon_shared_{_worker()}_"
    name = prefix + _schema_mark()
    with _connect(server_url) as connection:
        # Held for the run, so another run on the same server never empties
        # it under this one's tests; that run makes one of its own instead.
        taken = connection.execute("SELECT pg_try_advisory_lock(hashtext(%s))", (prefix,))
        if taken.fetchone() != (True,):
            name = _create(server_url, template=migrated_template)
            try:
                with _connect(_database(server_url, name)) as cleaner:
                    yield ProcessDatabase(_database(server_url, name), cleaner)
            finally:
                _drop(server_url, name)
            return
        _drop_others(connection, prefix, keep=name)
        if not _exists(connection, name):
            connection.execute(f'CREATE DATABASE "{name}" TEMPLATE "{migrated_template}"')
        with _connect(_database(server_url, name)) as cleaner:
            shared = ProcessDatabase(_database(server_url, name), cleaner)
            shared.empty()
            yield shared


@dataclass(frozen=True)
class ProcessDatabase:
    url: str
    cleaner: psycopg.Connection[tuple[object, ...]]

    def empty(self) -> None:
        """Let go of whatever a test left connected, then delete every row
        of every table the package owns, those that point at others first.
        Deleting the few rows a test leaves touches no file, where a
        truncate makes every table's files again.
        """
        self.cleaner.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
        with self.cleaner.transaction():
            for table in reversed(metadata.sorted_tables):
                self.cleaner.execute(f'DELETE FROM "{table.name}"')


@pytest.fixture
def migrated_database_url(process_database: ProcessDatabase) -> Iterator[str]:
    """A database at the latest migration with nothing in it, the process's
    own, emptied again when the test ends.
    """
    yield process_database.url
    process_database.empty()


def _create(server_url: str, *, template: str | None = None) -> str:
    name = f"unicon_test_{_worker()}_{uuid.uuid4().hex[:8]}"
    copied = f' TEMPLATE "{template}"' if template is not None else ""
    with _connect(server_url) as connection:
        connection.execute(f'CREATE DATABASE "{name}"{copied}')
    return name


def _drop(server_url: str, name: str) -> None:
    with _connect(server_url) as connection:
        connection.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _disconnect(connection: psycopg.Connection[tuple[object, ...]], name: str) -> None:
    connection.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
        " WHERE datname = %s AND pid <> pg_backend_pid()",
        (name,),
    )


def _worker() -> str:
    return os.environ.get("PYTEST_XDIST_WORKER", "main")


def _schema_mark() -> str:
    """A short hash of every migration, which names the databases kept
    between runs.
    """
    alembic = Path(upgrade_to_head.__code__.co_filename).parent / "alembic"
    digest = hashlib.sha256()
    for path in sorted(alembic.rglob("*.py")):
        digest.update(path.relative_to(alembic).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _exists(connection: psycopg.Connection[tuple[object, ...]], name: str) -> bool:
    found = connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
    return found.fetchone() is not None


def _drop_others(
    connection: psycopg.Connection[tuple[object, ...]], prefix: str, *, keep: str
) -> None:
    """Drop the databases under `prefix` but `keep`: ones a changed migration
    left behind, or a run stopped while building one.
    """
    found = connection.execute(
        "SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (prefix,)
    )
    for (name,) in found.fetchall():
        if name != keep:
            connection.execute(f'ALTER DATABASE "{name}" WITH IS_TEMPLATE false')
            connection.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _database(server_url: str, name: str) -> str:
    base, _, query = server_url.partition("?")
    return _plain(base.rsplit("/", 1)[0] + "/" + name + (f"?{query}" if query else ""))


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url, public_url=APP_URL, forgejo_public_url=FORGEJO_URL
    )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def fake(clock: FakeClock) -> FakeAdapters:
    """The in-memory git host with two users, `ada` (7) signed in and `bob` (8)."""
    adapters = FakeAdapters(public_url=FORGEJO_URL, sign_in_redirect_uri=CALLBACK, clock=clock)
    adapters.add_user(7, "ada", name="Ada Lovelace", email="ada@example.test")
    adapters.add_user(8, "bob")
    adapters.signed_in_user_id = 7
    return adapters


@pytest.fixture
async def setup(settings: Settings, fake: FakeAdapters, clock: FakeClock) -> AsyncIterator[Setup]:
    built = Setup.build(
        settings, callback_path=CALLBACK_PATH, adapters=fake, clock=clock, keys=key_from_name
    )
    try:
        yield built
    finally:
        await built.stop()


@pytest.fixture
async def setup_with_random_keys(
    settings: Settings, fake: FakeAdapters, clock: FakeClock
) -> AsyncIterator[Setup]:
    """A setup that files what it names under random keys, as a deployment
    does, so a test can tell a name from the key it is filed under.
    """
    built = Setup.build(
        settings, callback_path=CALLBACK_PATH, adapters=fake, clock=clock, keys=random_key
    )
    try:
        yield built
    finally:
        await built.stop()


@pytest.fixture
def held_setup(setup: Setup) -> Iterator[Setup]:
    """`setup`, held as the process's own for the test, so an action called
    with no setup uses it. Let go when the test ends, passed or failed.
    """
    hold(setup)
    try:
        yield setup
    finally:
        release()


@pytest.fixture
def held_setup_with_random_keys(setup_with_random_keys: Setup) -> Iterator[Setup]:
    """`setup_with_random_keys`, held as the process's own for the test, as
    `held_setup` holds `setup`.
    """
    hold(setup_with_random_keys)
    try:
        yield setup_with_random_keys
    finally:
        release()


@pytest.fixture
async def ctx(setup: Setup) -> AsyncIterator[Context]:
    """One unit of work, committed when the test ends."""
    async with setup.unit_of_work() as context:
        yield context


async def prepared(
    setup: Setup, organiser: Organiser, task: TaskId, result: Published | Draft | Preparing
) -> Published | Draft:
    """Finish a fixture's background preparation, preserving its exact save answer."""
    from pydantic import TypeAdapter

    from unicon.services.tasks.save import prepare
    from unicon.services.tasks.save.records import Preparing, Published

    if not isinstance(result, Preparing):
        return result
    await setup.settle()
    state = await prepare.read(setup, organiser, task)
    assert state is not None and state.status == "ready", state
    return TypeAdapter(Published).validate_python(state.result)


def request_of(files: Mapping[str, bytes]) -> dict[str, Any]:
    """The request a workflow's `main.yml` and values file were built from."""
    return read_request(files[MAIN_FILE], files[VALUES_FILE])


def request_text(request: Mapping[str, Any]) -> bytes:
    """A task request as YAML text, as a test edits one."""
    return dump_yaml(request)


async def head_request(setup: Setup, task: TaskId) -> bytes:
    """The task's request at its head, as YAML text."""
    from unicon.services.publications import task_files

    head = await setup.adapters.content.list_files(PLATFORM, task)
    async with setup.unit_of_work() as ctx:
        return request_text((await task_files.read_at(ctx, task, head.version)).request)


async def job_ports(
    setup: Setup, task: TaskId, path: str, step: str, at: VersionId | None = None
) -> dict[str, Any]:
    """Each port's value the task's own job for `step` is given in its file
    `path`, at `at` or the head."""
    content = (await setup.adapters.content.read_file(PLATFORM, task, path, at=at)).content
    jobs = load_mapping(path, content)["jobs"]
    [job] = [job for job in jobs.values() if job.get("name") == step]
    [primitive] = [each for each in job["steps"] if TYPES_ENV in each.get("env", {})]
    return {
        name.removeprefix(PORT_ENV): exact_json.loads(value)
        for name, value in primitive["env"].items()
        if name.startswith(PORT_ENV)
    }


async def save_task(
    setup: Setup,
    organiser: Organiser,
    task: TaskId,
    changes: Mapping[str, Edit],
    **options: Any,
) -> Published | Draft | Preparing:
    """`task_save.save` as a test writes it: a `task.yaml` edit among
    `changes` is the whole task request as YAML text, saved as the request,
    with the head's token when the edit names that file's token at the head,
    else the token it names."""
    from unicon.services.publications import task_files
    from unicon.services.tasks import save as task_save
    from unicon.services.tasks.save import RequestEdit

    rest = dict(changes)
    edit = rest.pop(TASK_FILE, None)
    if edit is not None:
        head = await setup.adapters.content.list_files(PLATFORM, task)
        token = edit.token
        if token == head.tokens.get(TASK_FILE):
            token = task_files.request_token(head)
        assert isinstance(edit.content, bytes)
        request = load_mapping(TASK_FILE, edit.content)
        options["request"] = RequestEdit(request, token or ConflictToken(""))
    return await task_save.save(setup, organiser, task, rest, **options)

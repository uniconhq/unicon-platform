"""Attacks by a contestant or an organiser that are not on the sandbox itself
(`test_escape.py`): each must be refused or come to nothing, and beside it its
harmless twin must go through. What is sent is in `attacks/`."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tarfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect

from bootstrap.compose import Compose
from bootstrap.forgejo import Forgejo
from tests.crowd import server
from tests.crowd.people import SESSION, Member, sign_in
from tests.e2e import api, stack
from tests.e2e.stack import APP, needs_stack
from tests.e2e.standard import Machine, needs_standard
from tests.examples import read, site
from tests.sample_site.contests import dump

pytestmark = [needs_stack]

ATTACKS = Path(__file__).parent / "attacks"
PROGRAMS = ATTACKS / "programs"
SQUARE = 'n = int(open("/data/input").read())\nprint(n * n)\n'
FREE = {"max": 100, "rate": {"count": 20, "per": 1}}
HIDDEN = b"7" + b" " * 299_998 + b"\n"
"""A test's input, large enough to be kept apart from the task."""
POINTER = (
    "version https://git-lfs.github.com/spec/v1\n"
    f"oid sha256:{hashlib.sha256(HIDDEN).hexdigest()}\nsize {len(HIDDEN)}\n"
)
PAGE = "<img src=x onerror=\"document.body.dataset.ran='yes'\">"
RAN = "document.documentElement.dataset.ran || document.body.dataset.ran"
TABS = 20

LIMITS = {
    "few": {"max": 3, "rate": {"count": 20, "per": 30}},
    "slow": {"max": 50, "rate": {"count": 1, "per": 60}},
}


def request(runs: list[str], limit: dict[str, Any]) -> dict[str, Any]:
    return {
        "workflow": "testbench/any-language@v1",
        "inputs": {
            "code": {"contestant": {"label": "Your solution"}},
            "language": {"contestant": {"options": ["python", "cpp"]}},
            "time_limit": 5,
            "memory_limit": 256,
        },
        "runs": [
            {"input": f"tests/{run}.in", "answer": f"tests/{run}.ans"} for run in runs
        ],
        "scoring": {
            "values": {"score": "sum(all.score)"},
            "show": {"always": {"values": ["score"], "outputs": ["log"]}},
        },
        "submissions": limit,
    }


@dataclass
class World:
    """Alice's contest, which Bob and Carol are in, and Mallory, who runs an org
    of their own."""

    alice: Member
    bob: Member
    carol: Member
    mallory: Member
    folder: Path
    stamp: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    contestants: dict[str, str] = field(default_factory=dict)

    @property
    def contest(self) -> str:
        return f"/orgs/attacked-{self.stamp}/contests/attacks"

    def task(self, name: str) -> str:
        return f"{self.contest}/tasks/{name}"

    def files(self, files: dict[str, str]) -> Path:
        """A folder of these."""
        folder = self.folder / uuid.uuid4().hex
        folder.mkdir()
        for name, content in files.items():
            (folder / name).write_text(content)
        return folder

    def upload(
        self, who: Member, task: str, code: Path, name: str | None = None
    ) -> dict[str, Any]:
        language = "cpp" if code.suffix == ".cpp" else "python"
        given: dict[str, site.Given] = {"code": code, "language": language}
        return site.uploaded(who.person(), self.task(task), given, name)

    def send(self, who: Member, task: str, code: Path, name: str | None = None) -> int:
        inputs = self.upload(who, task, code, name)
        return site.submit(who.person(), self.task(task), inputs)

    def score(self, who: Member, task: str, number: int) -> int:
        contestant = self.contestants[who.username]
        caller = self.alice.person().caller
        got = site.graded(caller, self.task(task), contestant, number, set())
        assert got["status"] == "done", got["status"]
        return int(got["run_values"][0]["number"])

    def write(self, state: str, tasks: list[str]) -> None:
        now = time.time()
        when = [time.strftime(api.WHEN, time.gmtime(now + d)) for d in (-60, 86400)]
        ways = [{"signup": {"name": "Anyone", "approval": "auto"}}]
        settings = {
            "name": "Attacks",
            "start": when[0],
            "end": when[1],
            "state": state,
            "visibility": "everyone",
            "contestants": {"most": 2},
            "registration": {"ways": ways},
            "tasks": [{"id": name} for name in tasks],
            "leaderboards": {
                "standings": {
                    "title": "Standings",
                    "audience": {"who": "everyone", "rows": "all"},
                    "columns": {"points": "otherwise(max(square.score), 0)"},
                    "sort": [{"points": "desc"}],
                    "display": ["points"],
                }
            },
        }
        caller = self.alice.person().caller
        file = f"{self.contest}/files/contest.yaml"
        body = {
            "content": dump(site.Formulas(caller).contest(settings)),
            "token": caller.get(file)["token"],
        }
        site.taken(api.send_confirmed(caller, "PUT", file, body))


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    people = []
    for name in ("alice", "bob", "carol", "mallory"):
        username = f"{name}{uuid.uuid4().hex[:8]}"
        people.append(sign_in(username, stack.create_account(username), {})[0])
    alice, bob, carol, mallory = people
    folder = tmp_path_factory.mktemp("attacks")
    made = World(alice, bob, carol, mallory, folder)
    caller = made.alice.person().caller
    org = made.contest.split("/")[2]
    site.make(caller, "/orgs", {"name": org})
    site.send(caller, "POST", f"/orgs/{org}/contests", {"name": "attacks"})
    workflow = site.Workflows(caller, made.stamp).ensure("testbench/any-language@v1")
    files = made.folder / "square"
    shutil.copytree(ATTACKS / "tests", files / "tests")
    (files / "tests/hidden.in").write_bytes(HIDDEN)
    (files / "tests/hidden.ans").write_text("49\n")
    shutil.copy(ATTACKS / "uploads/statement.md", files)
    tasks = {
        "square": request(["1", "2"], FREE),
        "hidden": request(["hidden"], FREE),
        **{name: request(["1"], limit) for name, limit in LIMITS.items()},
    }
    for name, asked in tasks.items():
        site.send(caller, "POST", f"{made.contest}/tasks", {"name": name})
        built = site.Formulas(caller).task(asked) | {"name": name, "workflow": workflow}
        saved = site.save_task(caller, made.task(name), built, files)
        assert saved.number is not None, saved.told
        site.wait_checked(caller, made.task(name), saved.number)
    made.write("published", list(tasks))
    for member, team in ((made.bob, PAGE), (made.carol, "Carol")):
        found = site.send(
            member.person().caller,
            "POST",
            f"{made.contest}/contestants",
            {"name": team},
        )
        made.contestants[member.username] = found["id"]
    return made


def test_a_program_cannot_write_its_own_result(world: World) -> None:
    twin = world.files({"square.py": SQUARE}) / "square.py"
    sent = {
        code.name: (who, world.send(who, "square", code))
        for who, code in (
            (world.carol, twin),
            (world.bob, PROGRAMS / "claims_full_marks.py"),
            (world.bob, PROGRAMS / "hands_over_links.py"),
        )
    }

    assert {n: world.score(who, "square", at) for n, (who, at) in sent.items()} == {
        "square.py": 2,
        "claims_full_marks.py": 0,
        "hands_over_links.py": 0,
    }


@pytest.mark.parametrize(
    "name",
    [
        "../square.py",
        "../../../../tmp/square.py",
        "/tmp/square.py",
        "..",
        ".git/hooks/post-checkout",
        ".git",
        ".GIT",
        "git~1",
        ".gitattributes",
        "square\0.py",
        "square\n.py",
        " square.py",
        f"{PAGE}.py",
        'square.py" onload="x',
    ],
)
def test_a_dangerous_file_name_is_refused(world: World, name: str) -> None:
    code = world.files({"square.py": SQUARE}) / "square.py"

    with pytest.raises(site.Refused) as refused:
        world.upload(world.bob, "square", code, name)

    assert refused.value.status == 422


def test_an_odd_file_name_is_only_a_name(world: World) -> None:
    code = world.files({"square.py": SQUARE}) / "square.py"
    names = [
        "my solution (final).py",
        "$(touch marked).py",
        "`touch marked`.py",
        "square;touch marked;.py",
        "--help.py",
        "-rf.py",
        "$HOME.py",
        "square&amp;.py",
        "${{ github.token }}.py",
    ]
    sent = {name: world.send(world.bob, "square", code, name) for name in names}

    scores = {name: world.score(world.bob, "square", at) for name, at in sent.items()}

    assert scores == dict.fromkeys(names, 2)


def test_a_file_that_claims_to_be_a_hidden_test_is_only_its_own_bytes(
    world: World,
) -> None:
    reads = (
        "from pathlib import Path\n"
        'beside = Path(__file__).with_name("beside.txt").read_bytes()\n'
        f"print(49 if len(beside) == {len(POINTER)} else -1)\n"
    )
    code = world.files({"main.py": reads, "beside.txt": POINTER})

    number = world.send(world.bob, "hidden", code)

    assert world.score(world.bob, "hidden", number) == 1
    kept = {
        path: world.bob.person().caller.request.get(APP + href).text()
        for path, href in files_of(world, world.bob, "hidden", number).items()
    }
    assert POINTER in kept.values()


def test_an_archive_with_a_link_is_never_unpacked(world: World) -> None:
    link = tarfile.TarInfo("main.py")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/hosts"
    archive = world.files({}) / "main.tar"
    with tarfile.open(archive, "w") as made:
        made.addfile(link)

    try:
        number = world.send(world.bob, "square", archive)
    except site.Refused as refused:
        assert refused.status == 422
        return

    assert world.score(world.bob, "square", number) == 0
    assert len(files_of(world, world.bob, "square", number)) == 1


def files_of(world: World, who: Member, task: str, number: int) -> dict[str, str]:
    """The address of each file `who` sent."""
    path = f"{world.task(task)}/submissions/{number}/files"
    listed = who.person().caller.get(path)["inputs"]["code"]["files"]
    return {each["path"]: each["href"] for each in listed}


def test_nothing_a_person_sends_runs_in_a_browser(
    world: World, browser: Browser
) -> None:
    uploads = ATTACKS / "uploads"
    code = world.files({"main.py": SQUARE})
    for name in ("page.html", "drawing.svg", "notebook.ipynb"):
        shutil.copy(uploads / name, code)
    pages = world.send(world.bob, "square", code)
    compiled = world.send(world.bob, "square", PROGRAMS / "says_html.cpp")
    assert world.score(world.bob, "square", pages) == 2
    world.score(world.bob, "square", compiled)

    for href in files_of(world, world.bob, "square", pages).values():
        sent = world.bob.person().caller.request.get(APP + href)
        assert sent.ok
        assert sent.headers["content-disposition"].startswith("attachment"), href

    contest = f"/contests/attacked-{world.stamp}/attacks"
    task = f"{contest}/tasks/square"
    contestant = world.contestants[world.bob.username]
    query = f"?task=square&contestant={contestant}"
    opened = [
        (world.carol, task, "A statement by a hostile organiser"),
        (world.carol, f"{contest}/leaderboards", PAGE),
        (world.bob, f"{task}?submission={pages}", "page.html"),
        (world.bob, f"{task}?submission={compiled}", "dataset.ran"),
        (world.alice, f"{world.contest}/gradings{query}", PAGE),
        (world.alice, f"{world.contest}/contestants", PAGE),
    ]
    for who, address, words in opened:
        page = page_of(browser, who)
        page.goto(APP + address)
        if address.endswith(f"={compiled}"):
            page.get_by_role("button", name=re.compile("^Show .*log$", re.I)).click()
        expect(page.locator("body")).to_contain_text(words)
        page.wait_for_timeout(1000)
        assert page.evaluate(RAN) is None, address
        page.context.close()

    twin = browser.new_page()
    twin.goto((uploads / "page.html").as_uri())
    assert twin.evaluate(RAN) == "yes"


def page_of(browser: Browser, who: Member) -> Page:
    context = browser.new_context()
    cookie = {"name": SESSION, "value": who.cookies[SESSION], "url": APP}
    context.add_cookies([cookie])  # type: ignore[list-item]
    return context.new_page()


@pytest.mark.parametrize(("task", "taken"), [("few", 3), ("slow", 1)])
def test_many_tabs_at_once_do_not_beat_a_limit(
    world: World, task: str, taken: int
) -> None:
    bob = world.bob.person()
    path = world.task(task)
    inputs = [
        world.upload(world.bob, task, world.files({"main.py": f"# {n}\n{SQUARE}"}))
        for n in range(TABS)
    ]
    ready = threading.Barrier(TABS)

    def press(tab: int) -> object:
        ready.wait()
        try:
            return site.submit(bob, path, inputs[tab])
        except site.Refused as refused:
            return refused.code

    with ThreadPoolExecutor(TABS) as pool:
        told = list(pool.map(press, range(TABS)))

    numbers = sorted(each for each in told if isinstance(each, int))
    assert numbers == list(range(1, taken + 1)), told
    listed = bob.caller.get(f"{path}/submissions")
    assert sorted(each["number"] for each in listed) == numbers


HOSTILE: dict[str, Any] = {
    "inputs": {"code": {"contestant": {"label": "Your solution"}}},
    "runs": [{"input": "tests/1.in", "answer": "tests/1.ans"}],
    "scoring": {
        "values": {
            "score": "sum(all.score)",
            "reached": "sum(all.reached)",
            "reached_by_value": 'exec("value/", python, all)',
        },
        "show": {"always": {"values": ["score", "reached", "reached_by_value"]}},
    },
    "checks": [
        {
            "submit": {"code": "solution/"},
            "expect": {"score": 1, "reached": 0, "reached_by_value": 0},
        }
    ],
    "submissions": FREE,
}
ELSEWHERE = "http://127.0.0.1:9"
"""Nothing answers there, so a refusal about the address itself came before
anything was fetched."""
NOT_PACKAGES = {
    "python.packages": [
        f"--index-url={ELSEWHERE}/simple",
        "-r /etc/hosts",
        "-e .",
        "../value",
        "file:///etc/hosts",
        "git+https://example.com/x.git",
        f"numpy\n--index-url={ELSEWHERE}/simple",
    ],
    "python.conda": [f"{ELSEWHERE}/channel::numpy", f"numpy --channel {ELSEWHERE}"],
    "java.packages": [f"x:y:1.0,url={ELSEWHERE}/x.jar", "../../x:y:1.0"],
    "javascript.packages": [
        "file:../value",
        f"{ELSEWHERE}/x.tgz",
        "github:example/x",
        "lodash@npm:other",
    ],
    "r.packages": ["ggplot2; touch marked"],
}
NOT_THE_TASKS = [
    "../../attacked/square.task/tests/1.in",
    "/etc/hosts",
    ".forgejo/workflows/main.yml",
    "tests/../../x",
]
TEXT_OF_THE_CI = "${{ github.token }}"


@dataclass
class Hostile:
    """A task in Mallory's own org, on a workflow of its own."""

    caller: api.Caller
    path: str
    request: dict[str, Any]
    files: Path

    def save(self, sets: dict[str, Any]) -> site.Saved:
        asked = read.changed(self.request, sets)
        return site.save_task(self.caller, self.path, asked, self.files)


@pytest.fixture(scope="module")
def hostile(world: World) -> Hostile:
    caller = world.mallory.person().caller
    org = f"hostile-{world.stamp}"
    contest = f"/orgs/{org}/contests/hostile"
    site.make(caller, "/orgs", {"name": org})
    site.send(caller, "POST", f"/orgs/{org}/contests", {"name": "hostile"})
    site.send(caller, "POST", f"{contest}/tasks", {"name": "reaches"})

    workflows = site.Workflows(caller, f"m{world.stamp}")
    workflows.ensure("testbench/any-language@v1")
    site.make(caller, "/workflows", {"owner": org, "name": "reaches"})
    folder = ATTACKS / "reaches"
    steps = workflows.renamed(read.read_yaml(folder / "request.yaml"))
    path = f"/workflows/{org}/reaches"
    site.save_draft(caller, path, folder, steps)
    site.send(caller, "POST", f"{path}/versions", {"version": "v1"})

    files = world.folder / "hostile"
    shutil.copytree(ATTACKS / "tests", files / "tests")
    for name, content in {
        "statement.md": "# Reaches\n",
        "solution/square.py": SQUARE,
        "value/reach.py": (folder / "reach/reach.py").read_text(),
        "value/program.yaml": (folder / "program.yaml").read_text(),
    }.items():
        (files / name).parent.mkdir(exist_ok=True)
        (files / name).write_text(content)
    request = site.Formulas(caller).task(HOSTILE)
    request |= {"name": "Reaches", "workflow": f"{org}/reaches@v1"}
    return Hostile(caller, f"{contest}/tasks/reaches", request, files)


def test_a_hostile_organisers_programs_reach_nothing(hostile: Hostile) -> None:
    """In a step, in a value and in the check of a save, which says so itself:
    the task is published only when its check passes."""
    saved = hostile.save({})

    assert saved.number is not None, saved.told
    site.wait_checked(hostile.caller, hostile.path, saved.number)


@pytest.mark.parametrize(
    ("setting", "package"),
    [(setting, each) for setting, listed in NOT_PACKAGES.items() for each in listed],
)
def test_what_is_not_a_package_is_refused_before_it_is_fetched(
    hostile: Hostile, setting: str, package: str
) -> None:
    saved = hostile.save({f"environment.{setting}": [package]})

    assert (saved.number, saved.when) == (None, "save")
    assert f"environment.{setting}" in saved.told[0][0]


@pytest.mark.parametrize("path", [*NOT_THE_TASKS, f"tests/{TEXT_OF_THE_CI}.in"])
def test_a_run_reads_only_its_tasks_files(hostile: Hostile, path: str) -> None:
    saved = hostile.save({"runs": [{"input": path, "answer": "tests/1.ans"}]})

    assert saved.number is None
    assert saved.told[0][0].startswith("runs"), saved.told


@pytest.mark.parametrize("setting", ["name", "inputs.code.contestant.label"])
def test_no_setting_holds_code_the_ci_would_run(hostile: Hostile, setting: str) -> None:
    saved = hostile.save({setting: TEXT_OF_THE_CI})

    assert saved.number is None
    assert saved.told[0][0] == setting


def test_a_gradings_token_reads_one_submission_and_dies_with_the_grading(
    world: World,
) -> None:
    slow = world.files({"slow.py": f"import time\ntime.sleep(4)\n{SQUARE}"})
    others = world.send(world.carol, "square", slow / "slow.py")
    number = world.send(world.bob, "square", slow / "slow.py")
    own, token = token_of(world.contestants[world.bob.username])
    other, _ = token_of(world.contestants[world.carol.username])
    note = {"content": "bWFyaw==", "message": "Written with a grading's token"}
    asks = {
        "its own": ("GET", f"/repos/{own}/contents", None),
        "writes": ("POST", f"/repos/{own}/contents/written.txt", note),
        "another's": ("GET", f"/repos/{other}/contents", None),
        "whose": ("GET", "/user", None),
        "people": ("GET", "/admin/users", None),
    }
    forgejo = Forgejo(Compose(stack.DEPLOY, ["compose.yaml"]), "forgejo")

    def answers() -> dict[str, int]:
        return {
            what: forgejo.api(method, path, token=token, body=body)[0]
            for what, (method, path, body) in asks.items()
        }

    during = answers()

    assert during.pop("its own") == 200
    assert set(during.values()) <= {401, 403, 404}, during
    assert world.score(world.bob, "square", number) == 2
    assert world.score(world.carol, "square", others) == 2
    deadline = time.monotonic() + 60
    while set(answers().values()) != {401}:
        assert time.monotonic() < deadline, answers()
        time.sleep(2)


def token_of(contestant: str) -> tuple[str, str]:
    """The submission's repository and the token to read it, as the machine that
    grades it is given them, once `contestant`'s latest grading has started."""
    place = uuid.UUID(contestant).hex
    latest = (
        "select event_payload from action_run "
        f"where event_payload like '%{place}%' order by id desc limit 1"
    )
    deadline = time.monotonic() + 60
    while not (found := server.rows(latest, "forgejo")):
        assert time.monotonic() < deadline, "the grading did not start"
        time.sleep(0.5)
    run = json.loads(json.loads(found[0]["event_payload"])["inputs"]["run"])
    return run["submission_repo"], run["submission_token"]


@needs_standard
def test_the_store_of_compiled_programs_holds_nothing_of_a_contestants(
    world: World, grading_machine: Machine
) -> None:
    """One machine grades them all, in this order."""
    finds = PROGRAMS / "finds_a_mark.cpp"
    reads, prints = SQUARE.splitlines(keepends=True)
    reads = f'if __name__ == "__main__": pass\n{reads}'
    rest = "#\nprint(-1)\n"
    apart = world.files({"main.py": reads, "other.py": prints + rest})
    whole = world.files({"main.py": reads + prints, "other.py": rest})
    sent = [
        (world.bob, PROGRAMS / "leaves_a_mark.cpp", 2),
        (world.carol, finds, 2),
        # The same bytes in the same order, divided at another place.
        (world.bob, apart, 0),
        (world.carol, whole, 2),
        # What Carol has already sent.
        (world.bob, finds, 2),
    ]

    for who, code, right in sent:
        number = world.send(who, "square", code)
        assert world.score(who, "square", number) == right, code.name

    assert grading_machine.sh("find /cache -name mark") == ""

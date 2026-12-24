"""Tries one case on the site: a task, workflow or contest with the case's own
change, refused where it must be, or taken and then graded as expected."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tests.e2e import api, stack
from tests.examples import compare, read, site
from tests.examples.people import Person
from tests.examples.play import DAY, Site, timed, titles_of, value_of, words_of
from tests.examples.read import Case
from tests.sample_site.contests import dump

SPARE = {"max": 100, "rate": {"count": 20, "per": 1}}
"""For the tasks whose own limits no case tries, so that many cases may share
one."""


class Group:
    """The cases of one group, in contests of its own. Cases that ask for the
    same task share it."""

    def __init__(self, on: Site, cases: list[Case]) -> None:
        first = cases[0]
        self._site = on
        self._organiser = on.organiser
        self._formulas = site.Formulas(on.organiser)
        self._group = first.group
        settings = read.read_yaml(first.folder / "cases.yaml")
        self._org = on.org(settings.get("org", "testbench"))
        self._one = threading.Lock()
        self._tasks: dict[str, threading.Event] = {}
        self._saved: dict[str, tuple[str, site.Saved]] = {}
        self._made = 0
        self._contestants: dict[tuple[str, str], str] = {}

    def differs(self, case: Case, contestant: Person) -> list[str]:
        """What went another way than the case says."""
        if "signup" in case.given:
            return self._signs_up(case, contestant)
        if "contest" in case.given:
            return self._sets_contest(case)
        if "workflow" in case.given:
            return self._saves_workflow(case)
        if "saves" in case.given:
            return self._saves_in_turn(case, contestant)
        request = case.request()
        path, saved = self._task(case, request)
        if case.refused and case.when != "submit":
            if saved.number is not None:
                return [f"saved as version {saved.number}, not refused"]
            wrong = compare.refusal_differs(case.refused, saved.told)
            if saved.when != case.when:
                wrong.append(f"refused at the {saved.when}, not the {case.when}")
            return wrong
        if saved.number is None:
            return [f"the task was refused at the {saved.when}: {saved.told}"]
        return self._hands_in(case, request, path, contestant)

    # Tasks

    def _new_task(self) -> str:
        """A contest of its own for each task, open to all, with nothing in
        the way of a save."""
        with self._one:
            self._made += 1
            name = f"{self._group[:18]}-{self._made}"
        contest = f"/orgs/{self._org}/contests/{name}"
        contests = f"/orgs/{self._org}/contests"
        site.send(self._organiser, "POST", contests, {"name": name})
        site.send(self._organiser, "POST", f"{contest}/tasks", {"name": "it"})
        return f"{contest}/tasks/it"

    def _task(self, case: Case, request: Any) -> tuple[str, site.Saved]:
        if not self._tries_limits(case):
            request["submissions"] = SPARE
        key = json.dumps([request, str(case.files)], sort_keys=True, default=str)
        with self._one:
            ready = self._tasks.get(key)
            mine = ready is None
            if ready is None:
                ready = self._tasks[key] = threading.Event()
        if mine:
            try:
                path = self._new_task()
                self._saved[key] = path, self._save(case, request, path)
                if self._saved[key][1].number is not None:
                    self._open(path)
            finally:
                ready.set()
        ready.wait()
        return self._saved[key]

    @staticmethod
    def _tries_limits(case: Case) -> bool:
        return "sends" in case.given

    def _save(self, case: Case, request: Any, path: str, **more: bool) -> site.Saved:
        try:
            request = self._formulas.task(request)
        except site.Refused as refused:
            return site.Saved(None, refused.told)
        request["workflow"] = self._site.workflows.ensure(request["workflow"])
        saved = site.save_task(self._organiser, path, request, case.files, **more)
        if saved.number is not None:
            site.wait_checked(self._organiser, path, saved.number)
        return saved

    def _open(self, task: str) -> None:
        now = time.time()
        settings = {
            "name": "Cases",
            "start": "0:00:00",
            "end": "24:00:00",
            "state": "published",
            "visibility": "everyone",
            "registration": {"ways": [{"signup": {"name": "All", "approval": "auto"}}]},
            "tasks": [{"id": "it"}],
        }
        self._write(task.rpartition("/tasks/")[0], timed(settings, now - 60, 1))

    def _write(self, contest: str, settings: Any) -> None:
        file = f"{contest}/files/contest.yaml"
        token = self._organiser.get(file)["token"]
        body = {"content": dump(settings), "token": token}
        site.taken(api.send_confirmed(self._organiser, "PUT", file, body))

    def _contestant(self, task: str, person: Person) -> str:
        contest = task.rpartition("/tasks/")[0]
        with self._one:
            key = contest, person.username
            if key not in self._contestants:
                mine = site.send(person.caller, "POST", f"{contest}/contestants", {})
                self._contestants[key] = str(mine["id"])
            return self._contestants[key]

    # Handing in

    def _hands_in(
        self, case: Case, request: Any, task: str, person: Person
    ) -> list[str]:
        contestant = self._contestant(task, person)
        inputs = site.inputs_of(request, case.given, case.programs)

        def send() -> int:
            sent = site.uploaded(person, task, inputs, case.given.get("sent_as"))
            return self._submit(person, task, sent)

        if "sends" in case.given:
            numbers, wrong = self._sends(case.given["sends"], person, task, inputs)
        elif case.refused:
            try:
                return [f"taken as {send()}, not refused"]
            except site.Refused as refused:
                return compare.refusal_differs(case.refused, refused.told)
        else:
            numbers, wrong = [send()], []
        for number in numbers:
            wrong += self._graded(case.expect, request, task, contestant, number)
        return wrong

    @staticmethod
    def _submit(person: Person, task: str, inputs: dict[str, Any]) -> int:
        while True:
            try:
                return site.submit(person, task, inputs)
            except site.Refused as refused:
                if refused.code != "rate_limited":
                    raise
                time.sleep(1)

    def _sends(
        self, sends: list[dict[str, Any]], person: Person, task: str, inputs: Any
    ) -> tuple[list[int], list[str]]:
        """The same files again and again, each time at its moment."""
        numbers: list[int] = []
        wrong: list[str] = []
        began = time.time()
        for each in sends:
            for _ in range(each.get("times", 1)):
                sent = site.uploaded(person, task, inputs)
                time.sleep(max(0.0, began + read.seconds(each["at"]) - time.time()))
                if not numbers:
                    began = time.time()
                refused = each.get("refused")
                try:
                    number = site.submit(person, task, sent)
                except site.Refused as told:
                    if refused is None:
                        wrong.append(f"at {each['at']}: {told}")
                        continue
                    wrong += compare.refusal_differs(refused, told.told)
                    if again := refused.get("again_at"):
                        off = told.retry_at() - began - read.seconds(again)
                        if abs(off) > 5:
                            wrong.append(f"told to wait until {off:.0f} s off {again}")
                else:
                    numbers.append(number)
                    if refused:
                        wrong.append(f"at {each['at']}: taken, not refused")
        return numbers, wrong

    def _graded(
        self,
        expect: dict[str, Any],
        request: Any,
        task: str,
        contestant: str,
        number: int,
    ) -> list[str]:
        by_program = site.worked_out(request)
        got = site.graded(self._organiser, task, contestant, number, by_program)
        titles = titles_of(request["workflow"])
        wrong = []
        if got["status"] != "done":
            wrong.append(f"its grading is {got['status']}")
        if "compiled" in expect and got["compiled"] != int(expect["compiled"]):
            wrong.append(f"compiled is {got['compiled']}")
        if "runs" in expect:
            words = words_of(got, titles)
            if words != read.spread(expect["runs"]):
                wrong.append(f"runs are {words}, not {expect['runs']}")
        values = {each["name"]: value_of(each) for each in got["run_values"]}
        wrong += compare.differs("values", expect.get("values") or {}, values)
        texts = f"{task}/organise/submissions/{number}/texts"
        for name, want in (expect.get("outputs") or {}).items():
            given = [
                self._output(got, run, titles, name, texts, contestant)
                for run in got["runs"]
            ]
            wants = want if isinstance(want, list) else [want] * len(given)
            if len(wants) != len(given) or not all(
                map(compare.same, wants, given, strict=True)
            ):
                wrong.append(f"{name} is {str(given)[:300]}, not {str(want)[:300]}")
        if "log_at_most" in expect:
            log = self._text(texts, got["once"]["texts"]["log"], contestant)
            kept, cut, _ = log.rpartition("\n[compile log cut at ")
            if not cut or len(kept.encode()) > expect["log_at_most"]:
                wrong.append(f"the compile log is {len(log.encode())} bytes")
        return wrong

    def _output(
        self,
        got: Any,
        run: Any,
        titles: dict[str, str],
        name: str,
        path: str,
        contestant: str,
    ) -> Any:
        """The output `name`, a number, a word or a text, as `run` gave it or as
        a step done once did for every run."""
        once = got["once"]
        found = once["reports"] | {n: o["word"] for n, o in once["outcomes"].items()}
        found |= {titles.get(r["title"]): r["number"] for r in run["reports"]}
        found |= {titles.get(o["title"]): o["word"] for o in run["outcomes"]}
        if name in found:
            return found[name]
        texts = {titles.get(title, title): ref for title, ref in run["texts"].items()}
        ref = (once["texts"] | texts).get(name)
        return None if ref is None else self._text(path, ref, contestant)

    def _text(self, path: str, ref: Any, contestant: str) -> str:
        at = f"{api.API}{path}/{ref['output']}/{ref['name']}?contestant={contestant}"
        return str(self._organiser.request.get(at).text())

    # Saves one after another

    def _saves_in_turn(self, case: Case, person: Person) -> list[str]:
        path = self._new_task()
        wrong: list[str] = []
        opened = False
        for n, each in enumerate(case.given["saves"], 1):
            request = case.request(each["set"])
            request["submissions"] = SPARE
            with cut_off(each.get("blocked") or []):
                saved = self._save(case, request, path, wait=each.get("waits", True))
            if refused := each.get("refused"):
                wrong += compare.refusal_differs(refused, saved.told)
            elif saved.number is None and saved.when != "preparing":
                wrong.append(f"save {n} was refused: {saved.told}")
            if saved.number is not None and not opened:
                self._open(path)
                opened = True
            if n in case.expect["by_save"]:
                one = Case(case.folder, {}, case.given | {"saves": None})
                one.programs, one.expect = case.programs, case.expect["by_save"][n]
                wrong += [
                    f"save {n}: {w}" for w in self._hands_in(one, request, path, person)
                ]
        return wrong

    # Workflows and contests

    def _saves_workflow(self, case: Case) -> list[str]:
        """As a new version of the workflow itself, so that one may name
        itself."""
        use = case.given["workflow"]
        folder = read.workflow_folder(use)
        request = read.changed(read.workflow_request(use), case.sets)
        for step in request["steps"]:
            if step["use"] != "unicon/exec":
                self._site.workflows.ensure(step["use"])
        path = f"/workflows/{self._site.workflows.ensure(use).partition('@')[0]}"
        request = self._site.workflows.renamed(request)
        with self._site.workflows.alone:
            try:
                site.save_draft(self._organiser, path, folder, request)
                version = {"version": f"v{int(time.time() * 10) % 10**8}"}
                site.send(self._organiser, "POST", f"{path}/versions", version)
            except site.Refused as refused:
                told = [(by_id(at, request), words) for at, words in refused.told]
                assert case.refused is not None, told
                return compare.refusal_differs(case.refused, told)
        return ["taken, not refused"] if case.refused else []

    def _sets_contest(self, case: Case) -> list[str]:
        """Its tasks are saved once, in a contest every such case then
        changes."""
        name = case.given["contest"]
        contests = read.kept_or_made("cases", case.group, "contests")
        # On its own beside the group's tasks, or a folder with its own.
        alone = contests / f"{name}.yaml"
        whole = contests.parent if alone.exists() else contests / name
        settings = read.read_yaml(alone if alone.exists() else whole / "contest.yaml")
        contest = self._contest_of(case, name, whole)
        settings = read.changed(settings, case.sets)
        if made := case.given.get("makes"):
            site.send(self._organiser, "POST", f"{contest}/tasks", {"name": made})
        try:
            settings = self._formulas.contest(settings)
            settings["state"] = "draft"
            settings.setdefault(
                "registration",
                {"ways": [{"signup": {"name": "All", "approval": "auto"}}]},
            )
            self._write(contest, timed(settings, time.time() + DAY, 1))
        except site.Refused as refused:
            if not case.refused:
                return [f"refused: {refused.told}"]
            return compare.refusal_differs(case.refused, refused.told)
        return ["taken, not refused"] if case.refused else []

    def _contest_of(self, case: Case, name: str, whole: Path) -> str:
        path = f"/orgs/{self._org}/contests/{name}"
        with self._one:
            if name in self._tasks:
                return path
            self._tasks[name] = threading.Event()
            contests = f"/orgs/{self._org}/contests"
            site.send(self._organiser, "POST", contests, {"name": name})
            problems: dict[str, str] = {}
            if (whole / "timeline.yaml").exists():
                problems = read.read_yaml(whole / "timeline.yaml").get("problems") or {}
            for task in case.given["tasks"]:
                site.send(self._organiser, "POST", f"{path}/tasks", {"name": task})
                request = read.read_yaml(whole / "tasks" / f"{task}.yaml")
                request = self._formulas.task(request)
                uses = self._site.workflows.ensure(request["workflow"])
                request["workflow"] = uses
                files = read.problem(problems.get(task, f"{case.group}-{task}"))
                saved = site.save_task(
                    self._organiser,
                    f"{path}/tasks/{task}",
                    request,
                    files,
                )
                assert saved.number is not None, saved.told
        return path

    def _signs_up(self, case: Case, person: Person) -> list[str]:
        path = self._new_task()
        saved = self._save(case, case.request(), path)
        assert saved.number is not None, saved.told
        contest = path.rpartition("/tasks/")[0]
        settings = {
            "name": "Teams",
            "start": "0:00:00",
            "end": "1:00:00",
            "state": "published",
            "visibility": "everyone",
            "contestants": {"most": 2},
            "registration": {"ways": [{"signup": {"name": "All", "approval": "auto"}}]},
            "tasks": [{"id": "it"}],
        }
        self._write(contest, timed(settings, time.time() + DAY, 1))
        body = {"name": case.given["signup"]["team"]}
        try:
            made = site.send(person.caller, "POST", f"{contest}/contestants", body)
        except site.Refused as refused:
            if not case.refused:
                return [f"refused: {refused.told}"]
            return compare.refusal_differs(case.refused, refused.told)
        if case.refused:
            return ["taken, not refused"]
        return [] if made["name"] == body["name"] else [f"signed up as {made['name']}"]


def by_id(at: str, request: Any) -> str:
    """`at` with a step named by its id where the site gives its place."""
    parts = at.split(".")
    if len(parts) > 1 and parts[0] == "steps" and parts[1].isdigit():
        steps = request["steps"]
        if int(parts[1]) < len(steps):
            parts[1] = steps[int(parts[1])]["id"]
    return ".".join(parts)


@contextmanager
def cut_off(names: list[str]) -> Iterator[None]:
    """The server finds none of the sites `names` while it lasts. Nothing else
    may be saving then."""
    if not names:
        yield
        return
    into = [*stack.COMPOSE, "exec", "-T", "--user", "root", "backend", "sh", "-euc"]
    lines = "\\n".join(f"127.0.0.1 {name}\\n::1 {name}" for name in names)

    def run(script: str) -> None:
        subprocess.run([*into, script], cwd=stack.DEPLOY, check=True)

    run(f"cp /etc/hosts /tmp/hosts && printf '{lines}\\n' >> /etc/hosts")
    try:
        yield
    finally:
        run("cat /tmp/hosts > /etc/hosts && rm /tmp/hosts")

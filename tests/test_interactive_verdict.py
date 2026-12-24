"""The verdict script judgekit/interactive@v1 ships, in the sample site's
verdict/, on hand-written facts as each linked step gives them.

Its run after the linked steps, on the facts exec writes, is in
tests/e2e/test_demo_workflows.py.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from ruamel.yaml import YAML

WORKFLOW = (
    Path(__file__).resolve().parent.parent
    / "examples/sample-site/workflows/judgekit/interactive/v1"
)
VERDICT = WORKFLOW / "verdict"
EXEC = Path(__file__).resolve().parents[2] / "primitive-exec"
"""primitive-exec's checkout beside this repo."""


def load_verdict() -> ModuleType:
    spec = importlib.util.spec_from_file_location("verdict", VERDICT / "verdict.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verdict = load_verdict()


def ran(ended: str = "finished", verdict: str | None = None) -> dict[str, Any]:
    """One linked step's facts, as exec writes them, with the
    judge's `verdict` among its values when given."""
    facts: dict[str, Any] = {
        "time_ms": 10,
        "memory_kb": 4096,
        "ended": ended,
        "ended_at": 100,
    }
    if verdict is not None:
        facts["values"] = {"verdict": verdict}
    return facts


def encoded(facts: dict[str, Any]) -> dict[str, bytes]:
    """Each step's facts as the file exec writes."""
    return {name: json.dumps(each).encode() for name, each in facts.items()}


OK, WRONG = "accepted", "wrong_answer"

CASES = [
    # Rule 3: the judge's accepted.
    ("accepted", ran(), ran(verdict=OK), OK),
    # Rule 1: the judge's wrong answer stands, however the contestant ended.
    ("wrong", ran(), ran(verdict=WRONG), WRONG),
    ("wrong, contestant crashed", ran("crashed"), ran(verdict=WRONG), WRONG),
    ("wrong, contestant over time", ran("time_limit"), ran(verdict=WRONG), WRONG),
    ("judge names a word", ran(), ran(verdict="memory_limit"), "memory_limit"),
    # Rule 2: the contestant's limit or crash.
    ("contestant crashed", ran("crashed"), ran(verdict=OK), "runtime_error"),
    ("contestant over time", ran("time_limit"), ran(verdict=OK), "time_limit"),
    ("contestant over memory", ran("memory_limit"), ran(verdict=OK), "memory_limit"),
    ("contestant over output", ran("output_limit"), ran(verdict=OK), "output_limit"),
]


@pytest.mark.parametrize(
    ("contestant", "judge", "expected"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_the_rules(
    contestant: dict[str, Any], judge: dict[str, Any], expected: str
) -> None:
    assert verdict.decide(contestant, judge) == expected


def run_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, facts: dict[str, bytes]
) -> dict[str, str]:
    """Run `main` as exec does: each step's `facts` as its data, a fresh
    outbox. Returns what it left in its outbox."""
    work, outbox = tmp_path / "run", tmp_path / "out"
    work.mkdir()
    outbox.mkdir()
    for name, content in facts.items():
        (work / name).write_bytes(content)
    monkeypatch.setattr(verdict, "DATA", work)
    monkeypatch.setattr(verdict, "OUTBOX", outbox)
    verdict.main()
    return {path.name: path.read_text() for path in outbox.iterdir()}


def test_an_accepted_run_scores_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    judge = ran() | {"values": {"verdict": OK, "guesses": 10}}
    facts = {"contestant": ran(), "judge": judge}
    written = run_script(tmp_path, monkeypatch, encoded(facts))
    assert written == {"verdict": "accepted\n", "score": "1\n"}


def test_any_other_verdict_scores_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = {"contestant": ran("time_limit"), "judge": ran(verdict=OK)}
    written = run_script(tmp_path, monkeypatch, encoded(facts))
    assert written == {"verdict": "time_limit\n", "score": "0\n"}


@pytest.mark.parametrize(
    "facts",
    [
        {},
        {"contestant": b"not json", "judge": b"not json"},
        encoded({"contestant": ran()}),
        encoded({"contestant": ran(), "judge": ran()}),
    ],
)
def test_facts_it_cannot_read_end_it_with_an_error_and_no_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, facts: dict[str, bytes]
) -> None:
    """exec then gives the script's `values_error`, and the run ends there."""
    with pytest.raises((OSError, ValueError, KeyError)):
        run_script(tmp_path, monkeypatch, facts)
    assert list((tmp_path / "out").iterdir()) == []


def test_every_ending_of_the_programs_form_is_a_verdict() -> None:
    """Each way a program may end besides `finished`, as the sibling exec
    checkout's programs form names them, is a verdict: a limit by its name,
    a crash `runtime_error`."""
    exec_yaml = EXEC / "primitive.yaml"
    if not exec_yaml.is_file():
        pytest.skip("no primitive-exec checkout beside this repo")
    declared = YAML(typ="safe").load(exec_yaml)
    programs = declared["forms"]["programs"]
    ended = list(programs["inputs"]["programs"]["outputs"]["ended"]["outcomes"])
    assert ended[0] == "finished"
    words = {name: verdict.word({"ended": name}) for name in ended[1:]}
    assert words == {
        "time_limit": "time_limit",
        "memory_limit": "memory_limit",
        "output_limit": "output_limit",
        "crashed": "runtime_error",
    }


def test_the_manifest_declares_the_verdict_and_the_score() -> None:
    """The verdict is an outcome listing every word the rules give: the
    judge's two and the contestant's limits and crash."""
    assert YAML(typ="safe").load(VERDICT / "program.yaml") == {
        "values": {
            "verdict": {
                "type": "outcome",
                "outcomes": {
                    "accepted": "green",
                    "wrong_answer": "red",
                    "time_limit": "amber",
                    "memory_limit": "amber",
                    "output_limit": "amber",
                    "runtime_error": "red",
                },
            },
            "score": {"better": "higher", "at_least": 0, "at_most": 1},
        }
    }


def test_the_workflow_links_a_contestant_and_a_judge_and_hands_on_their_facts() -> None:
    workflow = YAML(typ="safe").load(WORKFLOW / "request.yaml")
    assert "test" not in workflow
    steps = {step["id"]: step for step in workflow["steps"]}
    assert list(steps) == ["contestant", "judge", "decide"]
    assert workflow["links"] == ["contestant <-> judge"]
    contestant, judge = steps["contestant"]["with"], steps["judge"]["with"]
    assert {steps[name]["use"] for name in steps} == {"unicon/exec"}
    assert contestant["program"] == ["${{ inputs.code }}"]
    assert contestant["language"] == "${{ inputs.language }}"
    assert judge["program"] == ["${{ inputs.judge }}"]
    assert judge["language"] == "${{ inputs.judge_language }}"
    assert "manifest" not in contestant
    assert "manifest" in judge
    decide = steps["decide"]
    assert decide["with"]["program"] == ["${{ workflow.verdict/ }}"]
    assert decide["with"]["language"] == "python"
    assert decide["with"]["manifest"] == "${{ workflow.verdict/program.yaml }}"
    assert decide["with"]["data"] == {
        "contestant": "${{ steps.contestant.facts }}",
        "judge": "${{ steps.judge.facts }}",
    }
    outputs = workflow["outputs"]
    assert outputs["verdict"]["from"] == "${{ steps.decide.verdict }}"
    assert outputs["score"]["from"] == "${{ steps.decide.score }}"
    assert outputs["time_ms"]["from"] == "${{ steps.contestant.time_ms }}"
    assert outputs["memory_kb"]["from"] == "${{ steps.contestant.memory_kb }}"
    assert outputs["ended"]["from"] == "${{ steps.contestant.ended }}"
    assert outputs["log"]["from"] == "${{ steps.contestant.log }}"


def test_the_script_has_no_dependency() -> None:
    source = (VERDICT / "verdict.py").read_text()
    imports = {
        line.split()[1]
        for line in source.splitlines()
        if line.startswith(("import ", "from "))
    }
    assert imports <= {"json", "pathlib", "typing"}

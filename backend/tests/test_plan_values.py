"""What a step's input is given: the JSON a job's file holds for each kind,
and that it reads back as it was written, by Unicon and by exec."""

from typing import Any

import pytest

from tests.conftest import exec_module
from unicon.domain.run_plan.values import (
    FromContestant,
    FromStep,
    LockedSet,
    PerRun,
    Plain,
    RunsFile,
    TaskFile,
    WorkflowFile,
    Written,
    read,
    write,
)

WRITTEN: list[tuple[Written | PerRun, str]] = [
    (Plain("python"), '"python"'),
    (TaskFile("tests/1.in"), '{"task": "/tests/1.in"}'),
    (WorkflowFile("diff/"), '{"workflow": "/diff/"}'),
    (WorkflowFile("diff/", 0), '{"workflow": "/diff/", "pin": 0}'),
    (WorkflowFile("diff/", 2), '{"workflow": "/diff/", "pin": 2}'),
    (FromContestant("code"), '{"contestant": "code"}'),
    (FromContestant("code", 2), '{"contestant": "code", "part": 2}'),
    (FromStep("solution", "output"), '{"step": "solution", "output": "output"}'),
    (RunsFile(("r1", "r2")), '{"runs": ["r1", "r2"]}'),
    (LockedSet("task"), '{"task": "/lock.json", "set": "task"}'),
    (PerRun((Plain("1"), Plain("2.5"))), '{"value": ["1", "2.5"]}'),
    (PerRun((TaskFile("1.in"), TaskFile("2.in"))), '{"task": ["/1.in", "/2.in"]}'),
    (
        PerRun((FromContestant("a", 1), FromContestant("a", 2))),
        '{"contestant": "a", "part": [1, 2]}',
    ),
]


@pytest.mark.parametrize(("value", "text"), WRITTEN)
def test_each_kind_reads_back_as_it_was_written(value: Written | PerRun, text: str) -> None:
    assert write(value) == text
    assert read(text) == value


@pytest.mark.parametrize(("value", "text"), WRITTEN)
def test_exec_reads_each_kind_as_unicon_wrote_it(value: Written | PerRun, text: str) -> None:
    assert exec_module("values").read(text, "data") == _as_exec_holds(value)


def _as_exec_holds(value: Written | PerRun) -> Any:
    """`value` as exec's own kinds, whose paths start at a checkout's top."""
    kinds = exec_module("values")
    match value:
        case PerRun(each):
            return kinds.PerRun([_as_exec_holds(one) for one in each])
        case Plain(given):
            return kinds.Plain(given)
        case TaskFile(path):
            return kinds.TaskFile(f"/{path}")
        case WorkflowFile(path, pin):
            return kinds.WorkflowFile(f"/{path}", pin)
        case FromContestant(name, part):
            return kinds.FromContestant(name, part)
        case FromStep(step, output):
            return kinds.FromStep(step, output)
        case RunsFile(runs):
            return kinds.RunsFile(list(runs))
        case LockedSet(name):
            return kinds.TaskLock("/lock.json", name)


@pytest.mark.parametrize(("value", "text"), [(2, '"2"'), (2.50, '"2.5"'), (True, '"true"')])
def test_a_plain_value_is_written_as_text(value: object, text: str) -> None:
    assert write(Plain(value)) == text


@pytest.mark.parametrize("text", ["null", '["a -> b"]', '{"task": 5}', '{"seed": "x"}'])
def test_what_unicon_does_not_write_reads_as_it_is(text: str) -> None:
    assert isinstance(read(text), Plain)

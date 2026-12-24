"""A task's plan: each step is placed by what it reads, a grading is one
pipeline, its shown runs first, and taint follows a hidden file into the steps
that run the contestant's code beside it.
"""

import hashlib
import math
import re
from collections.abc import Mapping
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from tests.conftest import exec_module, offer_only
from tests.test_run_task import (
    CARTPOLE,
    CARTPOLE_FILES,
    CARTPOLE_PATHS,
    CARTPOLE_TASK,
    ISLANDS,
    ISLANDS_AFTER,
    ISLANDS_ALWAYS,
    ISLANDS_PATHS,
    JUDGE_MANIFEST,
    JUDGED,
    JUDGED_PATHS,
    JUDGED_TASK,
    MEAN,
    MEAN_MANIFEST,
    MEAN_PATHS,
    TITLED,
    TOUR,
    TOUR_FILES,
    TOUR_PATHS,
    TOUR_TASK,
    built_in,
    workflow_of,
)
from unicon.adapters.registries.fake import FakePackages
from unicon.domain import exact_json
from unicon.domain.blocks.evaluate import Column, RunResult, evaluate
from unicon.domain.blocks.numbers import Better
from unicon.domain.checks import CHECKS_ROOM, RUNS_KEPT, check_room, keep_runs
from unicon.domain.content import blob_id, named_by
from unicon.domain.definitions import parse_task
from unicon.domain.environment import (
    PLATFORMS,
    TASK_SET,
    Environment,
    EnvironmentLock,
    LanguageLock,
    Locked,
    own_set,
)
from unicon.domain.machines import Ask
from unicon.domain.plan_basics import RESULT_MAX
from unicon.domain.primitives import PrimitiveDeclaration, exec_declaration, exec_room_mb
from unicon.domain.run_plan import (
    FileFact,
    PipelineStep,
    RunPlan,
    RunPlanCheck,
    RunStep,
    files_named,
    once_steps,
    plan_runs,
    run_plan_changes,
    steps_run_again,
)
from unicon.domain.run_plan.environment_plan import with_environment
from unicon.domain.run_plan.models import Beside, Reads
from unicon.domain.run_plan.plan_helpers import run_name
from unicon.domain.run_plan.values import (
    FromContestant,
    FromStep,
    Inputs,
    Links,
    LockedSet,
    NamedFiles,
    Plain,
    Programs,
    RunsFile,
    Several,
    TaskFile,
    WorkflowFile,
)
from unicon.domain.run_task import check_run_task
from unicon.domain.run_workflow import WorkflowFiles, check_run_workflow
from unicon.domain.yaml_models import path_text
from unicon.services.publications.planning import matching
from unicon.testing import check_written

COMMIT = "c" * 40


@pytest.fixture(scope="module")
def primitives() -> dict[str, PrimitiveDeclaration]:
    return {"unicon/exec": exec_declaration()}


def planned(
    primitives: Mapping[str, PrimitiveDeclaration],
    task: str,
    workflow: str,
    files: Mapping[str, bytes],
    paths: frozenset[str],
    *,
    sizes: Mapping[str, int] | None = None,
    manifests: Mapping[str, bytes] | None = None,
    environment: EnvironmentLock | None = None,
) -> RunPlanCheck:
    """The plan of `task` over `workflow` and its `files`, each task file
    in `paths` 3 bytes long but those `sizes` gives, and hashed as if it held
    its path.
    """
    definition = parse_task(task)
    parsed, checked = check_written(
        workflow_of(workflow), primitives, WorkflowFiles(frozenset(files), files)
    )
    assert checked.problems == []
    found = check_run_task(
        definition,
        parsed,
        checked,
        paths,
        manifests or {},
        previous=None,
        submitted=False,
    )
    assert found.problems == [] and found.task is not None
    named = files_named(parsed, found.task)
    task_files = {
        path: FileFact(size=(sizes or {}).get(path, 3), blob=blob_id(path.encode()))
        for entry in named.task
        for path in named_by(paths, entry)
    }
    workflow_files = {
        path: FileFact(size=len(files[path]), blob=blob_id(files[path]))
        for entry in named.workflow
        for path in named_by(files, entry)
    }
    result = plan_runs(
        definition,
        parsed,
        checked,
        found.task,
        ref=str(definition.workflow),
        workflow_id="w1",
        commit=COMMIT,
        task_files=task_files,
        workflow_files=workflow_files,
    )
    if environment is None or result.plan is None:
        return result
    plan = with_environment(result.plan, environment, found.task.contestant)
    return RunPlanCheck([], plan, result.refused)


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def ok(found: RunPlanCheck) -> RunPlan:
    assert found.problems == [] and found.refused == []
    assert found.plan is not None
    return found.plan


def refused(found: RunPlanCheck) -> dict[str, list[str]]:
    """What a save says: why there is no plan, or the limits and policy it
    refuses one for."""
    assert (found.plan is None) == bool(found.problems)
    problems: dict[str, list[str]] = {}
    for problem in found.problems or found.refused:
        problems.setdefault(path_text(problem["path"]), []).append(problem["message"])
    return problems


def islands(
    primitives: Mapping[str, PrimitiveDeclaration], task: str = ISLANDS, **kw: Any
) -> RunPlanCheck:
    workflow, files = built_in("unicon/classic@v6")
    return planned(primitives, task, workflow, files, ISLANDS_PATHS, **kw)


def laid_out(plan: RunPlan) -> dict[str, list[tuple[str, tuple[str, ...] | None]]]:
    """Each pipeline's steps in the order they run: name and runs."""
    return {
        kind: [(step.step, step.runs) for step in steps] for kind, steps in plan.pipelines.items()
    }


def ids(plan: RunPlan, *numbers: int) -> tuple[str, ...]:
    """The ids of the plan's runs at these places, counted from 1."""
    return tuple(plan.runs[n - 1].id for n in numbers)


def held(plan: RunPlan, name: str, kind: str = "grading") -> PipelineStep:
    return next(step for step in plan.pipeline(kind) if step.step == name)  # type: ignore[arg-type]


# Islands, step by step


def test_islands_reads_as_written_step_by_step(primitives: dict[str, PrimitiveDeclaration]) -> None:
    plan = ok(islands(primitives))
    r1, r2, r3, r4 = ids(plan, 1, 2, 3, 4)

    assert {step: each.class_ for step, each in plan.steps.items()} == {
        "solution": "grading_per_run",
        "compare": "grading_per_run",
        "build-compare": "save_once",
    }
    assert laid_out(plan) == {
        "save": [("build-compare", None)],
        "grading": [
            ("solution", (r1, r2, r3, r4)),
            ("compare", (r1, r2, r3, r4)),
        ],
    }
    assert plan.steps["build-compare"].inputs == {
        "source": Several((WorkflowFile("diff/", 0),)),
        "language": Plain("python"),
    }
    solution = plan.steps["solution"].items or {}
    assert solution[r3].inputs == {
        "program": Several((FromContestant("code"),)),
        "language": FromContestant("language"),
        "data": NamedFiles({"input": TaskFile("tests/3.in")}),
        "cpu_time_limit": Plain(2),
        "memory_limit": Plain(256),
    }
    compare = plan.steps["compare"].items or {}
    assert compare[r1].inputs == {
        "program": Several((WorkflowFile("diff/", 0),)),
        "language": Plain("python"),
        "manifest": WorkflowFile("diff/program.yaml", 0),
        "cpu_time_limit": Plain(3),
        "memory_limit": Plain(256),
        "data": NamedFiles(
            {"output": FromStep("solution", "output"), "answer": TaskFile("samples/1.ans")}
        ),
    }
    # The samples' runs see only what contestants are shown; the tests' runs
    # run the contestant's code on their own hidden input.
    assert solution[r1].tainted is None and compare[r1].tainted is None
    assert solution[r3].tainted == Beside(TaskFile("tests/3.in"))
    assert compare[r3].tainted == Reads("solution")
    assert plan.steps["build-compare"].tainted is None
    assert plan.notes == ()
    assert [(run.id, run.early) for run in plan.runs] == [
        (r1, True),
        (r2, True),
        (r3, False),
        (r4, False),
    ]
    assert plan.workflow.commit == COMMIT
    assert set(plan.workflow.files) == {"diff/diff.py", "diff/program.yaml"}
    assert set(plan.task_files) == ISLANDS_PATHS - {"task.yaml", "statement.md"}
    assert plan.contestant["code"].max_size == 1048576
    assert plan.reports["score"].step == "compare"
    # Each number's worse side is read from the plan: a missing score counts
    # as 0, and a missing time has no bound to count as.
    assert {
        name: (each.better, each.at_least, each.at_most) for name, each in plan.reports.items()
    } == {
        "verdict": (None, None, None),
        "score": ("higher", 0, 1),
        "ended": (None, None, None),
        "time_ms": ("lower", 0, None),
        "memory_kb": ("lower", 0, None),
        "log": (None, None, None),
    }
    assert plan.reports["score"].column() == Column(Better.HIGHER, Fraction(0), Fraction(1))
    # An outcome report keeps its words and colours, and its column reads words.
    assert plan.reports["verdict"].outcomes == {"accepted": "green", "wrong_answer": "red"}
    assert plan.reports["verdict"].column().outcomes == {
        "accepted": "green",
        "wrong_answer": "red",
    }
    assert (plan.steps["compare"].words or {})["verdict"] == ("accepted", "wrong_answer")
    # A build gives only whether it compiled.
    assert plan.steps["build-compare"].words == {"outcome": ("finished", "compile_error")}
    # The contestant's code compiles in solution itself, once for its batch: its
    # log and a compile error are the same for every run, and its compile
    # error is what `compiled` reads. The diff script compiles at the save.
    assert (plan.steps["solution"].once_outputs, plan.steps["solution"].once_outcomes) == (
        ("log",),
        ("compile_error",),
    )
    assert plan.steps["solution"].compiled is True
    assert plan.steps["compare"].compiled is None
    assert plan.steps["build-compare"].once_outputs is None
    assert plan.steps["build-compare"].boxes == 1
    assert plan.steps["solution"].boxes == 1


def test_a_classic_task_builds_its_checker_at_the_save_and_grades_with_two_steps(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """unicon/classic@v6's diff script is the task's own, so the save builds
    it, and a source of it that does not compile refuses the publication;
    each grading pipeline holds the contestant's solution, compiled with its
    runs, and compare."""
    plan = ok(islands(primitives))

    assert [step.step for step in plan.pipeline("save")] == ["build-compare"]
    assert [step.step for step in plan.pipeline("grading")] == ["solution", "compare"]


def test_a_workflow_step_named_as_a_build_the_planner_adds_is_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    workflow, files = built_in("unicon/classic@v6")
    workflow = workflow.replace("id: solution", "id: build-compare").replace(
        "steps.solution.", "steps.build-compare."
    )

    found = planned(
        primitives, ISLANDS, workflow, {**files, "request.yaml": workflow.encode()}, ISLANDS_PATHS
    )

    assert refused(found) == {
        "workflow": [
            "The workflow has a step called build-compare, the name the check that compare's "
            "source compiles takes. Rename that step."
        ]
    }


def test_a_value_named_as_a_build_of_a_workflow_step_is_refused_naming_that_build(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    text = MEAN.replace("    mean: {block: exec", "    compare: {block: exec").replace(
        "total, mean]", "total, compare]"
    )

    problems = refused(mean(primitives, text))

    assert problems["scoring.values.compare"] == [
        "The check that a workflow step's source compiles is called build-compare, the name "
        "compare's program step takes. Rename the value or the step."
    ]


def test_a_step_reading_only_the_tasks_files_runs_in_each_grading_and_is_built_at_the_save(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """compare reads only the task's own files here. Only the planner's own
    steps run at the save, so compare runs in each grading, and its
    build at the save refuses a source that does not compile."""
    workflow, files = built_in("unicon/classic@v6")
    workflow = workflow.replace(
        "        output: ${{ steps.solution.output }}\n", "        output: ${{ inputs.answer }}\n"
    )

    plan = ok(
        planned(
            primitives,
            ISLANDS,
            workflow,
            {**files, "request.yaml": workflow.encode()},
            ISLANDS_PATHS,
        )
    )

    assert plan.steps["compare"].class_ == "grading_per_run"
    assert {step.step for step in plan.pipeline("save")} == {"build-compare"}


def test_a_step_that_tells_its_compile_once_given_a_language_per_run_is_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Its batch would build a program for each language and tell the
    first one's log and compile error for every run."""
    text = ISLANDS.replace(
        "  language: {contestant: {options: [cpp, python], default: cpp}}\n", ""
    ).replace("answer: samples/1.ans}", "answer: samples/1.ans, language: cpp}")
    text = text.replace("answer: samples/2.ans}", "answer: samples/2.ans, language: python}")
    text = text.replace("answer: tests/3.ans}", "answer: tests/3.ans, language: cpp}")
    text = text.replace("input: tests/4.in}", "input: tests/4.in, language: cpp}")

    assert refused(islands(primitives, text)) == {
        "workflow": [
            "solution is given a program, language or entry that differs by run, but tells its "
            "compile once for every run. Give it one the same for every run."
        ]
    }


def test_a_step_takes_the_time_it_compiles_in_once_whatever_runs_it_holds(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(islands(primitives))
    once = primitives["unicon/exec"].forms["one"].limits
    assert once.once_time_ms == 40000

    # Four runs of 3 s each, 4 * (3 * 2000 + 3000) ms, and the compile once;
    # the build at the save runs nothing but its 1 s and the compile.
    compare = held(plan, "compare")
    assert compare.limits.time_ms == 4 * (3 * 2000 + 3000) + 40000
    assert held(plan, "build-compare", "save").limits.time_ms == 1000 + 40000


def test_an_exec_step_reads_the_cache(primitives: dict[str, PrimitiveDeclaration]) -> None:
    plan = ok(islands(primitives))
    assert plan.steps["solution"].cache and plan.steps["build-compare"].cache


def test_a_batch_sums_its_runs_time_and_holds_the_most_of_the_rest(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(islands(primitives))
    r1, r2, r3, r4 = ids(plan, 1, 2, 3, 4)
    solution = held(plan, "solution")

    # Each of the four runs: 2 s gives 2 * 2000 + 3000 ms, and the step
    # compiles once before them, in exec's 40 s. 256 MB gives 512 MB, less
    # than C++'s build of 704 MB with exec's room of 64 MB, the most of the
    # two languages the task offers, with the contestant's program, which it
    # compiles into at most 32 MB, on top. A Python submission needs only the 512 MB.
    assert solution.limits.time_ms == 28000 + 40000
    assert solution.limits.memory_mb == 704 + 64 + 32
    assert solution.memory_by == {"language": {"cpp": 704 + 64 + 32, "python": 512 + 32}}
    items = plan.steps["solution"].items or {}
    assert plan.items_of(solution) == [(run, items[run].inputs) for run in (r1, r2, r3, r4)]
    # The diff script's build compiles Python, in 128 MB, beside exec's room.
    assert held(plan, "build-compare", "save").limits.memory_mb == 128 + 64


KOTLIN_ISLANDS = ISLANDS.replace("options: [cpp, python]", "options: [cpp, kotlin]")


def test_a_grading_reserves_the_memory_of_its_own_language(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """The plan holds the most memory any offered language needs, Kotlin's
    build here; a C++ submission's grading reserves C++'s, which is
    less."""
    plan = ok(islands(primitives, KOTLIN_ISLANDS))

    def memory(inputs: dict[str, Any]) -> int:
        return held(plan.chosen(inputs), "solution").limits.memory_mb

    assert held(plan, "solution").limits.memory_mb == 1600 + 64 + 32
    assert memory({"language": {"value": "kotlin"}}) == 1600 + 64 + 32
    assert memory({"language": {"value": "cpp"}}) == 704 + 64 + 32
    assert memory({}) == 1600 + 64 + 32
    # A regrade of a submission in a language the task no longer offers.
    assert memory({"language": {"value": "ruby"}}) == 1600 + 64 + 32
    # A step whose memory follows no language keeps its own.
    assert held(plan.chosen({"language": {"value": "cpp"}}), "compare") == held(plan, "compare")


def test_a_grading_asks_a_machine_for_the_memory_of_its_own_language(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """The plan asks for the most any offered language needs; a C++
    submission's grading asks for C++'s."""
    plan = ok(islands(primitives, KOTLIN_ISLANDS))
    chosen = plan.chosen({"language": {"value": "cpp"}})

    assert plan.ask(plan.pipeline("grading")).memory_mb == 1600 + 64 + 32
    assert chosen.ask(chosen.pipeline("grading")).memory_mb == 704 + 64 + 32


def test_a_container_holds_the_program_it_copies_and_not_the_data_it_binds(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(islands(primitives, sizes={"tests/3.ans": 300 * 1024 * 1024}))

    # The diff script's 256 MB gives 512 MB, with the compiled diff script,
    # up to 32 MB, on top. The solution's output and the 300 MB answer are
    # data, bound read-only.
    assert held(plan, "compare").limits.memory_mb == 512 + 32


def test_linked_programs_need_a_box_each(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    task = JUDGED_TASK.replace(
        "    always:\n      values: [moves]\n", "    after_deadline:\n      values: [moves]\n"
    )
    plan = ok(
        planned(
            primitives,
            task,
            JUDGED,
            {"request.yaml": JUDGED.encode()},
            JUDGED_PATHS,
            manifests={"judge/program.yaml": JUDGE_MANIFEST},
        )
    )

    assert plan.steps["contestant+judge"].boxes == 2
    assert plan.ask(plan.pipeline("grading")).cores == 2
    assert not any("cores" in note for note in plan.notes)
    one = ok(
        planned(
            primitives,
            task + "cores: 1\n",
            JUDGED,
            {"request.yaml": JUDGED.encode()},
            JUDGED_PATHS,
            manifests={"judge/program.yaml": JUDGE_MANIFEST},
        )
    )
    assert one.ask(one.pipeline("grading")).cores == 1
    assert (
        "The task's cores are 1, fewer than the 2 programs a step runs at once, so they may "
        "wait for a core and run past their wall time limit."
    ) in one.notes
    # Both programs' 256 MB and the programs form's room of 1024 MB, more
    # than Python's build with exec's room, with both compiled
    # programs, each up to 32 MB, on top.
    assert held(plan, "contestant+judge").limits.memory_mb == 256 + 256 + 1024 + 32 + 32
    assert plan.steps["contestant+judge"].inputs == {
        "programs": Programs(
            {
                "contestant": {
                    "program": Several((FromContestant("code"),)),
                    "language": Plain("python"),
                    "cpu_time_limit": Plain(1),
                    "memory_limit": Plain(256),
                },
                "judge": {
                    "program": Several((TaskFile("judge/"),)),
                    "language": Plain("python"),
                    "manifest": TaskFile("judge/program.yaml"),
                    "cpu_time_limit": Plain(3),
                    "memory_limit": Plain(256),
                },
            }
        ),
        "links": Links(("contestant -> judge", "judge -> contestant")),
    }


def without_memory_limit(workflow: str, given: str) -> str:
    assert f"memory_limit: {given}" in workflow
    return re.sub(rf"\n *memory_limit: {re.escape(given)}", "", workflow)


def test_a_program_given_no_memory_limit_is_planned_for_execs_default(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Its own step's, and each linked program's in their sum."""
    workflow, files = built_in("unicon/classic@v6")

    def compared(workflow: str) -> int:
        plan = ok(planned(primitives, ISLANDS, workflow, files, ISLANDS_PATHS))
        return held(plan, "compare").limits.memory_mb

    assert compared(without_memory_limit(workflow, "256")) == compared(workflow) == 512 + 32

    def judged(workflow: str) -> int:
        files = {"request.yaml": workflow.encode()}
        manifests = {"judge/program.yaml": JUDGE_MANIFEST}
        task = JUDGED_TASK.replace("always", "after_deadline")
        plan = ok(planned(primitives, task, workflow, files, JUDGED_PATHS, manifests=manifests))
        return held(plan, "contestant+judge").limits.memory_mb

    limited = JUDGED.replace("memory_limit: 256", "memory_limit: 512", 1)
    assert limited != JUDGED
    assert judged(limited) == 512 + 256 + 1024 + 32 + 32
    assert judged(without_memory_limit(limited, "256")) == judged(limited)


def judged_over(primitives: dict[str, PrimitiveDeclaration], runs: int) -> RunPlan:
    """`JUDGED`, a step of two programs, planned over `runs` runs."""
    task = JUDGED_TASK.replace("  judge_time_limit: 3\n", "").replace("always", "after_deadline")
    task += "runs:\n" + "".join(f"  - {{judge_time_limit: 1.{n:02}}}\n" for n in range(runs))
    return ok(
        planned(
            primitives,
            task,
            JUDGED,
            {"request.yaml": JUDGED.encode()},
            JUDGED_PATHS,
            manifests={"judge/program.yaml": JUDGE_MANIFEST},
        )
    )


@pytest.mark.parametrize(("runs", "each"), [(96, None), (97, "7.91")])
def test_many_runs_say_what_each_program_may_print_and_leave(
    primitives: dict[str, PrimitiveDeclaration], runs: int, each: str | None
) -> None:
    said = (
        f"Each program of the step contestant+judge may print and leave at most {each} MB in a run"
    )
    assert judged_over(primitives, runs).notes == (
        () if each is None else (f"{said}, as the step's {runs} runs share 1536 MB.",)
    )


def test_what_a_save_says_each_program_may_print_is_what_exec_gives_it(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    item = exec_module("inputs").Item("main", 1, programs=(None, None), runs=97)
    given = math.floor(100 * item.output_limit / 1024**2) / 100

    [note] = judged_over(primitives, 97).notes
    assert f"may print and leave at most {given:g} MB in a run" in note


def test_what_a_step_reads_is_listed_for_its_pipeline(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(islands(primitives))

    read = plan.files_read(held(plan, "compare"))

    assert read.task == {"samples/1.ans", "samples/2.ans", "tests/3.ans", "tests/4.ans"}
    assert read.workflow == {"diff/diff.py", "diff/program.yaml"}
    assert read.outputs == {("solution", "output")}
    assert plan.files_read(held(plan, "build-compare", "save")).workflow == {
        "diff/diff.py",
        "diff/program.yaml",
    }
    assert plan.files_read(held(plan, "solution")).contestant == {
        ("code", None),
        ("language", None),
    }


# The three tasks


def test_cartpole_is_one_grading_pipeline(primitives: dict[str, PrimitiveDeclaration]) -> None:
    plan = ok(planned(primitives, CARTPOLE_TASK, CARTPOLE, CARTPOLE_FILES, CARTPOLE_PATHS))
    r1, r2, r3, r4, r5, r6 = ids(plan, 1, 2, 3, 4, 5, 6)

    # The contestant's weights are in its program, so it compiles in the
    # grading.
    assert laid_out(plan) == {"grading": [("episode", (r1, r2, r3, r4, r5, r6))]}
    episode = plan.steps["episode"]
    # Each outcome output keeps its words, so a word it does not list is a fault.
    assert (episode.words or {})["ended"] == (
        "finished",
        "time_limit",
        "memory_limit",
        "output_limit",
        "crashed",
    )
    assert (episode.items or {})[r4].inputs["program"] == Several(
        (WorkflowFile("runner/", 0), FromContestant("weights"))
    )


def test_a_titled_tour_keeps_each_parts_title_and_size(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(planned(primitives, TITLED, TOUR, TOUR_FILES, TOUR_PATHS))
    details = plan.contestant["route"].part_details or ()
    assert [(part.title, part.max_size) for part in details] == [
        ("Small grid", 10 * 1024 * 1024),
        ("Big grid", 50 * 1024 * 1024),
    ]
    assert plan.contestant["route"].max_size == 50 * 1024 * 1024
    plain = ok(planned(primitives, TOUR_TASK, TOUR, TOUR_FILES, TOUR_PATHS))
    assert run_plan_changes(plain, plan) == ("The largest size of part 2 of route changed.",)
    renamed = ok(
        planned(primitives, TITLED.replace("Small grid", "Other"), TOUR, TOUR_FILES, TOUR_PATHS)
    )
    assert run_plan_changes(plan, renamed) == ()
    route = plan.contestant["route"]
    assert route.part_details is not None
    added = route.part_details[-1].model_copy(update={"title": "Third", "max_size": 1024})
    longer = plan.model_copy(
        update={
            "contestant": {
                **plan.contestant,
                "route": route.model_copy(
                    update={"parts": 3, "part_details": (*route.part_details, added)}
                ),
            }
        }
    )
    assert run_plan_changes(plan, longer) == ("The largest size of part 3 of route changed.",)


def test_tour_gives_each_run_its_own_part(primitives: dict[str, PrimitiveDeclaration]) -> None:
    plan = ok(planned(primitives, TOUR_TASK, TOUR, TOUR_FILES, TOUR_PATHS))
    r1, r2 = ids(plan, 1, 2)

    items = plan.steps["check"].items or {}
    assert items[r1].inputs["data"] == NamedFiles(
        {"input": TaskFile("parts/1.in"), "route": FromContestant("route", 1)}
    )
    assert items[r2].inputs["data"] == NamedFiles(
        {"input": TaskFile("parts/2.in"), "route": FromContestant("route", 2)}
    )
    assert plan.contestant["route"].parts == 2
    assert [run.key for run in plan.runs] == [
        {"input": "parts/1.in", "route": {"part": 1}},
        {"input": "parts/2.in", "route": {"part": 2}},
    ]
    assert set(plan.pipelines) == {"save", "grading"}
    assert plan.files_read(held(plan, "check")).contestant == {("route", 1), ("route", 2)}


def task_manifest_tour(primitives: dict[str, PrimitiveDeclaration]) -> RunPlan:
    workflow = TOUR.replace("  best: number\n", "  best: number\n  manifest: file\n").replace(
        "${{ workflow.checker/program.yaml }}", "${{ inputs.manifest }}"
    )
    task = TOUR_TASK.replace("route: 1}", "route: 1, manifest: check/one.yaml}").replace(
        "route: 2}", "route: 2, manifest: check/two.yaml}"
    )
    values = (
        b"values:\n  length: {at_least: 0}\n  score: {better: higher, at_least: 0, at_most: 1}\n"
    )
    plan = ok(
        planned(
            primitives,
            task,
            workflow,
            {**TOUR_FILES, "request.yaml": workflow.encode()},
            TOUR_PATHS | {"check/one.yaml", "check/two.yaml"},
            manifests={
                "check/one.yaml": values + b"  moves: {type: text, optional: true}\n",
                "check/two.yaml": values + b"  turns: {at_least: 0}\n",
            },
        )
    )

    return plan


def test_a_step_given_the_tasks_manifest_writes_every_value_of_its_files(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = task_manifest_tour(primitives)
    # The checker writes what its file declares, so each value is an output
    # of the step, one some file leaves out optional.
    outputs = plan.steps["check"].outputs
    assert (outputs["length"], outputs["score"]) == ("number", "number")
    assert (outputs["moves?"], outputs["turns?"]) == ("text", "number")
    assert "turns" not in outputs


def test_a_tasks_manifest_keeps_report_meaning(primitives: dict[str, PrimitiveDeclaration]) -> None:
    plan = task_manifest_tour(primitives)
    score = plan.reports["score"]
    assert (score.better, score.at_least, score.at_most) == ("higher", 0, 1)
    assert plan.reports["length"].at_least == 0


def test_a_task_manifest_missing_score_counts_as_zero_in_a_fold(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = task_manifest_tour(primitives)
    r1, r2 = ids(plan, 1, 2)
    outcomes = evaluate(
        {"total": {"block": "sum", "over": {"runs": "all"}, "of": {"run": ["all", "score"]}}},
        {
            "all": [
                RunResult(r1, reports={"score": 1}),
                RunResult(r2),
            ]
        },
        {},
        {name: report.column() for name, report in plan.reports.items()},
    )
    assert outcomes["total"].number == 1
    assert not outcomes["total"].waiting


def test_task_manifests_with_disagreeing_bounds_are_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    workflow = TOUR.replace("  best: number\n", "  best: number\n  manifest: file\n").replace(
        "${{ workflow.checker/program.yaml }}", "${{ inputs.manifest }}"
    )
    task = TOUR_TASK.replace("route: 1}", "route: 1, manifest: check/one.yaml}").replace(
        "route: 2}", "route: 2, manifest: check/two.yaml}"
    )
    parsed = workflow_of(workflow)
    found = check_run_task(
        parse_task(task),
        parsed,
        check_run_workflow(parsed, primitives, WorkflowFiles(frozenset(TOUR_FILES), TOUR_FILES)),
        TOUR_PATHS | {"check/one.yaml", "check/two.yaml"},
        {
            "check/one.yaml": b"values:\n  length: {at_least: 0}\n  score: {}\n",
            "check/two.yaml": b"values:\n  length: {at_least: 2}\n  score: {}\n",
        },
        previous=None,
        submitted=False,
    )
    assert found.task is None
    assert any(
        "check/one.yaml" in problem["message"]
        and "check/two.yaml" in problem["message"]
        and "Give it the same bounds in every file." in problem["message"]
        for problem in found.problems
    )


def test_a_tour_with_checks_plans_part_keys(primitives: dict[str, PrimitiveDeclaration]) -> None:
    task = (
        TOUR_TASK + "checks:\n  - submit: {route: [solutions/1.txt, solutions/2.txt]}\n"
        "    expect: {total: 2}\n"
    )
    plan = ok(
        planned(
            primitives,
            task,
            TOUR,
            TOUR_FILES,
            TOUR_PATHS | {"solutions/1.txt", "solutions/2.txt"},
        )
    )
    assert len(plan.checks()) == 1
    assert plan.runs[0].key["route"] == {"part": 1}


# Step classes


GENERATED = """\
inputs:
  code: folder
  seed: file
steps:
  - id: generate
    use: unicon/exec
    with:
      program: ["${{ workflow.gen/ }}"]
      language: python
      data: {seed: "${{ inputs.seed }}"}
      cpu_time_limit: 1
      memory_limit: 64
  - id: solution
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        generated: ${{ steps.generate.output }}
      cpu_time_limit: 1
      memory_limit: 64
outputs:
  time_ms: ${{ steps.solution.time_ms }}
"""
GENERATED_FILES = {"request.yaml": GENERATED.encode(), "gen/gen.py": b"print(1)\n"}
GENERATED_PATHS = frozenset({"task.yaml", "seeds/1", "seeds/2"})
GENERATED_TASK = """\
name: Generated
workflow: acme/generated@v1
inputs:
  code: contestant
runs:
  - {seed: seeds/1}
  - {seed: seeds/2}
scoring:
  values:
    total: {block: sum, over: {runs: all}, of: {run: [all, time_ms]}}
  show:
    after_deadline:
      values: [total]
"""


def test_a_generator_reading_a_repeated_input_runs_in_each_grading_once_per_run(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(planned(primitives, GENERATED_TASK, GENERATED, GENERATED_FILES, GENERATED_PATHS))
    r1, r2 = ids(plan, 1, 2)

    assert plan.steps["generate"].class_ == "grading_per_run"
    assert laid_out(plan) == {
        "save": [("build-generate", None)],
        "grading": [("generate", (r1, r2)), ("solution", (r1, r2))],
    }
    assert (plan.steps["generate"].items or {})[r2].inputs["data"] == NamedFiles(
        {"seed": TaskFile("seeds/2")}
    )


SELF_TESTED = """\
inputs:
  code: folder
  input: file
steps:
  - id: selftest
    use: unicon/exec
    with: {program: ["${{ inputs.code }}"], language: python, cpu_time_limit: 1, memory_limit: 64}
  - id: warmup
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        tested: ${{ steps.selftest.output }}
      cpu_time_limit: 1
      memory_limit: 64
  - id: solution
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data: {input: "${{ inputs.input }}", warm: "${{ steps.warmup.output }}"}
      cpu_time_limit: 1
      memory_limit: 64
outputs:
  time_ms: ${{ steps.solution.time_ms }}
"""
SELF_TESTED_TASK = """\
name: Self tested
workflow: acme/selftested@v1
inputs:
  code: contestant
runs:
  - {input: samples/1.in}
  - {input: tests/2.in}
scoring:
  groups:
    shown: {input: [samples/1.in]}
  show:
    always:
      runs: [{of: shown, fields: [input, time_ms]}]
    after_deadline:
      runs: [{of: all, fields: [time_ms]}]
"""


def test_once_steps_run_before_the_runs_that_read_them(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(
        planned(
            primitives,
            SELF_TESTED_TASK,
            SELF_TESTED,
            {"request.yaml": SELF_TESTED.encode()},
            frozenset({"task.yaml", "samples/1.in", "tests/2.in"}),
        )
    )
    r1, r2 = ids(plan, 1, 2)

    assert laid_out(plan) == {
        "grading": [
            ("selftest", None),
            ("warmup", None),
            ("solution", (r1, r2)),
        ],
    }


# Pipelines


def test_a_grading_runs_its_runs_in_the_tasks_order_whatever_is_shown(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """The hidden test comes first in the task, and is graded first."""
    task = SELF_TESTED_TASK.replace(
        "  - {input: samples/1.in}\n  - {input: tests/2.in}\n",
        "  - {input: tests/2.in}\n  - {input: samples/1.in}\n",
    )

    plan = ok(
        planned(
            primitives,
            task,
            SELF_TESTED,
            {"request.yaml": SELF_TESTED.encode()},
            frozenset({"task.yaml", "samples/1.in", "tests/2.in"}),
        )
    )
    r1, r2 = ids(plan, 1, 2)

    assert [(run.id, run.early) for run in plan.runs] == [(r1, False), (r2, True)]
    assert held(plan, "solution").runs == (r1, r2)


def test_compiled_shown_now_is_refused_nothing_with_or_without_a_shown_run(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """The contestant's code compiles in solution, once before its runs, so
    `compiled` is known whatever runs are shown."""
    alone = ISLANDS.replace(ISLANDS_ALWAYS, "    always:\n      values: [built]\n").replace(
        "  values:\n", "  values:\n    built: {fact: compiled}\n"
    )
    with_samples = ISLANDS.replace(
        "values: [sample_score, sample_time]", "values: [built, sample_score, sample_time]"
    ).replace("  values:\n", "  values:\n    built: {fact: compiled}\n")

    ok(islands(primitives, alone))
    plan = ok(islands(primitives, with_samples))
    assert laid_out(plan) == laid_out(ok(islands(primitives)))


def test_nothing_shown_during_the_contest_is_one_grading_pipeline(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    text = ISLANDS.replace(
        ISLANDS_ALWAYS + ISLANDS_AFTER,
        "    after_deadline:\n"
        "      values: [sample_score, sample_time, st1, st2, total]\n"
        "      runs: [{of: all, fields: [input, answer, verdict, score, time_ms]}]\n",
    )

    plan = ok(islands(primitives, text))

    assert set(plan.pipelines) == {"save", "grading"}
    assert [step.step for step in plan.pipeline("grading")] == ["solution", "compare"]


def test_a_report_given_once_may_be_listed_and_one_given_for_each_run_is_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    # log is solution's compile log, the same for every run of a batch.
    listed = "      values: [sample_score, sample_time]\n"
    ok(islands(primitives, ISLANDS.replace(listed, listed + "      outputs: [log]\n")))

    assert refused(
        islands(primitives, ISLANDS.replace(listed, listed + "      outputs: [time_ms]\n"))
    ) == {
        "scoring.show.always.outputs[0]": [
            "time_ms is given for each run, so show it among a run's fields."
        ]
    }
    assert refused(
        islands(
            primitives,
            ISLANDS.replace(
                "{of: all, fields: [verdict, score, time_ms]}",
                "{of: all, fields: [verdict, log]}",
            ),
        )
    ) == {
        "scoring.show.after_deadline.runs[0].fields[1]": [
            "log is given once for every run, so show it under outputs."
        ]
    }


# Taint


LINKED = """\
inputs:
  code: folder
  grader: folder
  input: file
steps:
  - id: compile
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}", "${{ inputs.grader }}"]
      language: python
      memory_limit: 256
  - id: run
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data: {built: "${{ steps.compile.output }}", input: "${{ inputs.input }}"}
      memory_limit: 256
outputs:
  score: ${{ steps.run.time_ms }}
"""
LINKED_TASK = """\
name: Linked
workflow: acme/linked@v1
inputs:
  code: contestant
  grader: grader/
runs:
  - {input: samples/1.in}
  - {input: tests/2.in}
scoring:
  groups:
    shown: {input: [samples/1.in]}
  values:
    fast: {block: max, over: {runs: shown}, of: {run: [shown, score]}}
  show:
    always:
      runs: [{of: shown, fields: [input, score]}]
    after_deadline:
      values: [fast]
      runs: [{of: all, fields: [score]}]
"""
LINKED_PATHS = frozenset({"task.yaml", "grader/grader.h", "samples/1.in", "tests/2.in"})
LINKED_SHOW = """\
    always:
      runs: [{of: shown, fields: [input, score]}]
    after_deadline:
      values: [fast]
      runs: [{of: all, fields: [score]}]
"""
LINKED_LATE = LINKED_TASK.replace(
    LINKED_SHOW,
    "    after_deadline:\n      values: [fast]\n      runs: [{of: all, fields: [input, score]}]\n",
)
WORDS = "every run reads `compile`, which runs the contestant's code beside `grader/`"


def linked(primitives: Mapping[str, PrimitiveDeclaration], task: str = LINKED_TASK) -> RunPlanCheck:
    return planned(primitives, task, LINKED, {"request.yaml": LINKED.encode()}, LINKED_PATHS)


def test_the_steps_done_once_are_classed_as_the_planner_classes_them(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(linked(primitives, LINKED_LATE))
    steps = workflow_of(LINKED).steps

    assert (
        once_steps(steps, plan.runs[0].key)
        == {step.id for step in steps if plan.steps[step.id].once}
        == {"compile"}
    )
    # A contestant's input given in parts differs per run, as a repeated one
    # does, so a step reading it is done for each run.
    tour = workflow_of(TOUR).steps
    assert once_steps(tour, ()) == {"check"}
    assert once_steps(tour, ("route",)) == set()


def test_a_hidden_grader_with_a_run_entry_shown_always_is_refused_with_its_words(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    problems = refused(linked(primitives))

    assert list(problems) == ["scoring.show.always.runs[0]"]
    assert WORDS in problems["scoring.show.always.runs[0]"][0]


def test_a_header_input_shown_always_taints_nothing_and_a_hidden_test_file_still_does(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """grader/ is a setting the task gives every run: shown under `inputs`,
    it is no secret for the contestant's code to signal about, while
    tests/2.in, which no run entry shows during the contest, still taints
    the run that reads it, as a note on what shows that run."""
    shown = LINKED_TASK.replace("    always:\n", "    always:\n      inputs: [grader]\n")

    plan = ok(linked(primitives, shown))
    (r1,) = ids(plan, 1)

    assert plan.steps["compile"].tainted is None
    assert [run.id for run in plan.runs if run.early] == [r1]
    assert plan.notes == ()
    hidden = shown.replace(
        "  - {input: samples/1.in}\n  - {input: tests/2.in}\n",
        "  - {input: tests/2.in}\n  - {input: tests/3.in}\n",
    ).replace("shown: {input: [samples/1.in]}", "shown: {input: [tests/2.in]}")
    unlisted = hidden.replace("fields: [input, score]", "fields: [score]")
    paths = frozenset({"task.yaml", "grader/grader.h", "tests/2.in", "tests/3.in"})
    flow = {"request.yaml": LINKED.encode()}

    tainted = ok(planned(primitives, unlisted, LINKED, flow, paths))

    assert tainted.steps["compile"].tainted is None
    assert [note.split(",")[1] for note in tainted.notes] == [
        " such as `run` beside `tests/2.in` in Run 1 · 2.in"
    ]
    # The same run entry showing the input it reads is no secret either.
    assert ok(planned(primitives, hidden, LINKED, flow, paths)).notes == ()


def test_a_hidden_grader_with_nothing_shown_during_the_contest_saves_as_one_pipeline(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(linked(primitives, LINKED_LATE))
    r1, r2 = ids(plan, 1, 2)

    assert laid_out(plan) == {"grading": [("compile", None), ("run", (r1, r2))]}
    assert plan.steps["compile"].tainted == Beside(TaskFile("grader/"))
    # What compile left holds what it ran beside the grader, so each run
    # runs the contestant's code beside it too.
    assert {run: item.tainted for run, item in (plan.steps["run"].items or {}).items()} == {
        r1: Beside(TaskFile("grader/")),
        r2: Beside(TaskFile("grader/")),
    }


def test_after_release_makes_no_run_early_but_is_refused_as_if_shown(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    task = LINKED_TASK.replace(
        LINKED_SHOW,
        "    always:\n"
        "      runs: [{of: shown, fields: [input]}]\n"
        "    after_deadline:\n"
        "      runs: [{of: all, fields: [score]}]\n"
        "    after_release:\n"
        "      runs: [{of: shown, fields: [score]}]\n",
    )

    problems = refused(linked(primitives, task))

    assert list(problems) == ["scoring.show.after_release.runs[0]"]
    assert WORDS in problems["scoring.show.after_release.runs[0]"][0]


def test_after_release_is_noted_over_runs_with_their_own_hidden_input(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    text = ISLANDS.replace(
        ISLANDS_AFTER,
        "    after_deadline:\n"
        "      values: [st2]\n"
        "      runs: [{of: all, fields: [verdict, score, time_ms]}]\n"
        "    after_release:\n"
        "      values: [st1]\n",
    )

    plan = ok(islands(primitives, text))
    r1, r2 = ids(plan, 1, 2)

    assert [run.id for run in plan.runs if run.early] == [r1, r2]
    assert plan.notes == (
        "st1 reads runs whose own steps run the contestant's code beside what contestants are not "
        "shown during the contest, such as `solution` beside `tests/3.in` in Run 3 · 3.in · 3.ans, "
        "so the contestant's code can signal a little about it through what st1 shows.",
        "all, shown after the deadline, holds runs st1 reads, so contestants see those runs "
        "before a release shows st1.",
    )


def test_a_task_with_no_values_is_noted(primitives: dict[str, PrimitiveDeclaration]) -> None:
    silent = ISLANDS[: ISLANDS.index("scoring:")] + "scoring: {}\n"

    assert ok(islands(primitives, silent)).notes == (
        "This task has no values, so a submission gets no score. If it should get one, add a "
        "value.",
    )


def test_a_save_says_what_its_workflow_is_warned_of(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    workflow, files = built_in("unicon/classic@v6")
    given = "        input: ${{ inputs.input }}\n"
    leaking = workflow.replace(given, f"{given}        answer: ${{{{ inputs.answer }}}}\n")

    notes = ok(planned(primitives, ISLANDS, leaking, files, ISLANDS_PATHS)).notes
    assert [note for note in notes if note.startswith("In ")] == [
        "In unicon/classic@v6: solution is given answer, so a contestant's program can copy it. "
        "Remove it, unless contestants may know it."
    ]


def test_the_contestants_code_beside_a_workflow_file_is_tainted(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(planned(primitives, CARTPOLE_TASK, CARTPOLE, CARTPOLE_FILES, CARTPOLE_PATHS))
    (r1,) = ids(plan, 1)

    assert (plan.steps["episode"].items or {})[r1].tainted == Beside(WorkflowFile("runner/", 0))
    assert plan.notes == (
        "reward reads runs whose own steps run the contestant's code beside what contestants are "
        "not shown during the contest, such as `episode` beside the workflow's `runner/` in "
        "Run 1 · cartpole · seed 1, so the contestant's code can signal a little about "
        "it through what reward shows.",
    )
    # A step running only the workflow's own program is not.
    tour = ok(planned(primitives, TOUR_TASK, TOUR, TOUR_FILES, TOUR_PATHS))
    assert all(item.tainted is None for item in (tour.steps["check"].items or {}).values())


def test_a_run_is_named_by_its_row_and_what_it_is_given_as_the_pages_do() -> None:
    key = {"input": "tests/1.in", "env": "cases/big/", "seed": Decimal("2.50"), "fast": True}
    assert run_name(3, {**key, "route": {"part": 2}}) == (
        "Run 3 · 1.in · big/ · seed 2.5 · fast true · Part 2"
    )
    assert run_name(1, {}) == "Run 1"


# `compiled` shown during the contest


BUILT_TASK = LINKED_TASK.replace(
    "    fast: {block: max",
    "    built: {fact: compiled}\n    fast: {block: max",
).replace(
    LINKED_SHOW,
    "    always:\n"
    "      values: [built]\n"
    "      inputs: [grader]\n"
    "      runs: [{of: shown, fields: [input]}]\n"
    "    after_deadline:\n"
    "      values: [fast]\n"
    "      runs: [{of: all, fields: [score]}]\n",
)


def built(primitives: Mapping[str, PrimitiveDeclaration], task: str = BUILT_TASK) -> RunPlanCheck:
    return planned(primitives, task, LINKED, {"request.yaml": LINKED.encode()}, LINKED_PATHS)


def test_compiled_reads_a_step_done_once_that_compiles_the_contestants_code(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(built(primitives))
    r1, r2 = ids(plan, 1, 2)

    assert laid_out(plan) == {"grading": [("compile", None), ("run", (r1, r2))]}
    assert plan.steps["compile"].compiled is True


def test_compiled_shown_during_the_contest_is_refused_nothing(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Showing `compiled` is the organiser's choice, whether a step
    compiles beside the hidden grader, or it is shown by its name or only
    after a release."""
    beside = BUILT_TASK.replace("      inputs: [grader]\n", "")
    named = BUILT_TASK.replace("      values: [built]\n", "      outputs: [compiled]\n")
    released = ISLANDS.replace(
        ISLANDS_ALWAYS, "    after_release:\n      values: [built]\n"
    ).replace("  values:\n", "  values:\n    built: {fact: compiled}\n")
    alone = ISLANDS.replace(ISLANDS_ALWAYS, "    always:\n      outputs: [compiled]\n")

    for task in (BUILT_TASK, beside, named):
        assert ok(built(primitives, task)).steps["compile"].compiled is True
    for text in (released, alone):
        assert ok(islands(primitives, text)).steps["solution"].compiled is True


# What a pipeline may take


WARMED = """\
inputs:
  code: folder
  warm_limit: number
  time_limit: number
  input: file
steps:
  - id: warm
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      cpu_time_limit: ${{ inputs.warm_limit }}
      memory_limit: 64
  - id: solution
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        input: ${{ inputs.input }}
      cpu_time_limit: ${{ inputs.time_limit }}
      memory_limit: 64
outputs:
  time_ms: ${{ steps.solution.time_ms }}
"""
WARMED_TASK = """\
name: Warmed
workflow: acme/warmed@v1
inputs:
  code: contestant
  warm_limit: 1
  time_limit: 400
runs:
  - {input: tests/1.in}
  - {input: tests/2.in}
scoring:
  show:
    after_deadline:
      runs: [{of: all, fields: [time_ms]}]
"""


def test_a_pipeline_over_the_wall_is_refused_at_what_raises_its_longest_step(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    found = planned(
        primitives,
        WARMED_TASK,
        WARMED,
        {"request.yaml": WARMED.encode()},
        frozenset({"task.yaml", "tests/1.in", "tests/2.in"}),
    )

    # Two runs of 400 s give 2 * (400 * 2000 + 3000) ms and the compile 40 s,
    # 28 minutes, and the warm-up and each step's start make 30; `warm_limit`,
    # which raises a shorter step, is not where to look.
    assert refused(found) == {
        "inputs.time_limit": [
            "The steps of a grading take 30 minutes, but a pipeline may take at most 25. The "
            "longest, solution, takes 28."
        ]
    }


def test_the_wall_is_checked_over_every_run_of_the_grading(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    within = ok(islands(primitives, ISLANDS.replace("time_limit: 2", "time_limit: 150")))
    over = refused(islands(primitives, ISLANDS.replace("time_limit: 2", "time_limit: 200")))

    # The grading holds all four runs of 150 s and a compile, within the
    # wall; at 200 s the samples' two runs alone would be within it, but the
    # grading is not.
    assert held(within, "solution").limits.time_ms == 4 * (150 * 2000 + 3000) + 40000
    assert [message.split(".")[0] for message in over["inputs.time_limit"]] == [
        "The steps of a grading take 31 minutes, but a pipeline may take at most 25",
    ]


def test_more_runs_than_any_time_limit_makes_room_for_are_refused_at_the_runs(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Each run's step is given 7 s at the least, so a lower limit helps nothing."""

    def of(count: int, limit: int) -> RunPlanCheck:
        tests = [f"tests/{number}.in" for number in range(1, count + 1)]
        text = WARMED_TASK.replace("time_limit: 400", f"time_limit: {limit}").replace(
            "  - {input: tests/1.in}\n  - {input: tests/2.in}\n",
            "".join(f"  - {{input: {test}}}\n" for test in tests),
        )
        files = {"request.yaml": WARMED.encode()}
        return planned(primitives, text, WARMED, files, frozenset({"task.yaml", *tests}))

    [message] = refused(of(1000, 1))["runs"]
    found = re.fullmatch(
        r"The steps of a grading take 120 minutes, but a pipeline may take at most 25\. Each run "
        r"is given at least 7 seconds, however low its time limit, so at most (\d+) of these 1000 "
        r"runs fit\. Give fewer runs\.",
        message,
    )
    assert found is not None, message
    most = int(found[1])

    ok(of(most, 1))
    assert list(refused(of(most + 1, 1))) == ["runs"]
    assert list(refused(of(most, 100))) == ["inputs.time_limit"]


# What a pipeline asks of a machine


SIDE_BY_SIDE = """\
inputs:
  code: folder
  input: file
  memory: number
steps:
  - id: compile
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      memory_limit: 64
  - id: first
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        input: ${{ inputs.input }}
      cpu_time_limit: 1
      memory_limit: ${{ inputs.memory }}
  - id: second
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        input: ${{ inputs.input }}
      cpu_time_limit: 1
      memory_limit: 3000
  - id: third
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        input: ${{ inputs.input }}
      cpu_time_limit: 1
      memory_limit: 3000
  - id: judge
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data: {built: "${{ steps.compile.output }}", input: "${{ inputs.input }}"}
      memory_limit: 64
outputs:
  time_ms: ${{ steps.third.time_ms }}
"""
SIDE_BY_SIDE_TASK = """\
name: Side by side
workflow: acme/sidebyside@v1
inputs:
  code: contestant
  memory: 3000
runs:
  - {input: tests/1.in}
  - {input: tests/2.in}
scoring:
  show:
    after_deadline:
      runs: [{of: all, fields: [time_ms]}]
"""


def side_by_side_plan(
    primitives: Mapping[str, PrimitiveDeclaration],
    memory: int = 3000,
) -> RunPlanCheck:
    return planned(
        primitives,
        SIDE_BY_SIDE_TASK.replace("memory: 3000", f"memory: {memory}"),
        SIDE_BY_SIDE,
        {"request.yaml": SIDE_BY_SIDE.encode()},
        frozenset({"task.yaml", "tests/1.in", "tests/2.in"}),
    )


def test_a_workflows_steps_are_listed_in_plan_order_and_none_waits_for_another(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Three boxed steps of 3288 MB each run one after another in
    the workflow's order, after the compile and before the judge, so a
    machine need hold only the largest of them alone."""
    plan = ok(side_by_side_plan(primitives))
    r1, r2 = ids(plan, 1, 2)
    grading = plan.pipeline("grading")

    assert [step.limits.memory_mb for step in grading[1:4]] == [3288, 3288, 3288]
    assert laid_out(plan) == {
        "grading": [
            ("compile", None),
            ("first", (r1, r2)),
            ("second", (r1, r2)),
            ("third", (r1, r2)),
            ("judge", (r1, r2)),
        ]
    }
    assert "depends_on" not in grading[0].model_dump()
    assert plan.ask(grading) == Ask(memory_mb=3288, cores=1)


def test_a_pipeline_asks_for_gpus_only_when_a_step_uses_one(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """The most GPUs and the most GPU memory of a step, as for memory."""
    plan = ok(side_by_side_plan(primitives))
    grading = plan.pipeline("grading")

    def using(step: PipelineStep, gpus: int, gpu_memory_mb: int) -> PipelineStep:
        limits = step.limits.model_copy(update={"gpus": gpus, "gpu_memory_mb": gpu_memory_mb})
        return step.model_copy(update={"limits": limits})

    gpu = (using(grading[1], 1, 5000), using(grading[2], 2, 3000), *grading[3:])

    assert plan.ask(grading).gpus is None
    assert plan.ask(gpu) == Ask(memory_mb=3288, cores=1, gpus=2, gpu_memory_mb=5000)
    # GPUs with no GPU memory asked ask for none.
    assert plan.ask((using(grading[1], 1, 0),)).gpu_memory_mb is None


def test_a_step_bigger_than_any_machine_still_plans(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Which machines exist is no part of a task's check: the save warns and
    a grading's start refuses (`unicon.services.machines`)."""
    plan = ok(side_by_side_plan(primitives, memory=30000))

    assert plan.ask(plan.pipeline("grading")).memory_mb == 30288


def test_a_task_asks_for_its_own_cores_and_disk_and_is_told_when_programs_may_wait(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """Left out, a pipeline asks for the most boxes one item of a step uses
    at once and no disk; set, the task's own, a warning when the cores are
    fewer than those boxes."""
    task = SIDE_BY_SIDE_TASK + "cores: 4\ndisk: 20\n"
    plan = ok(
        planned(
            primitives,
            task,
            SIDE_BY_SIDE,
            {"request.yaml": SIDE_BY_SIDE.encode()},
            frozenset({"task.yaml", "tests/1.in", "tests/2.in"}),
        )
    )

    assert plan.ask(plan.pipeline("grading")) == Ask(memory_mb=3288, cores=4, disk_gb=20)
    assert not any("cores" in note for note in plan.notes)


# What a save changes


def test_a_save_says_what_its_plan_changed(primitives: dict[str, PrimitiveDeclaration]) -> None:
    before = ok(islands(primitives))
    longer = ok(islands(primitives, ISLANDS.replace("time_limit: 2", "time_limit: 3")))
    shown = ok(
        islands(
            primitives,
            ISLANDS.replace("values: [st1, st2, total]", "values: [st2, total]").replace(
                "values: [sample_score,", "values: [st1, sample_score,"
            ),
        )
    )

    assert run_plan_changes(before, before) == ()
    assert run_plan_changes(before, longer) == ("The inputs of the step solution changed.",)
    assert run_plan_changes(before, shown) == ()
    fact = before.task_files["tests/3.in"].model_copy(update={"blob": "b" * 40})
    edited = before.model_copy(update={"task_files": {**before.task_files, "tests/3.in": fact}})
    assert run_plan_changes(before, edited) == ("The file tests/3.in changed.",)
    moved = before.model_copy(
        update={"workflow": before.workflow.model_copy(update={"commit": "d" * 40})}
    )
    assert run_plan_changes(before, moved) == (
        "The workflow unicon/classic@v6 moved to another commit.",
    )


def test_a_save_says_a_submission_runs_every_graded_step_again(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    # Nothing is reused, so a regrade runs every step of the grading
    # whatever changed; the build at the save is not one.
    assert steps_run_again(ok(islands(primitives))) == ("solution", "compare")


# What a release shows


RELEASING = ISLANDS.replace(
    ISLANDS_AFTER,
    "    after_deadline:\n"
    "      values: [st1]\n"
    "      runs: [{of: all, fields: [verdict, score, time_ms]}]\n"
    "    after_release:\n"
    "      values: [st2]\n"
    "      runs: [{of: st2_tests, fields: [verdict, score]}]\n",
)


def test_the_plan_holds_the_split_a_grading_takes_while_results_are_released(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(islands(primitives, RELEASING))
    r1, r2, r3, r4 = ids(plan, 1, 2, 3, 4)

    assert plan.released is not None and plan.released.early == (r1, r2, r3, r4)
    assert laid_out(plan) == laid_out(ok(islands(primitives)))
    assert plan.for_split(False) is plan
    released = plan.for_split(True)
    assert [run.early for run in released.runs] == [True, True, True, True]
    assert released.released is None
    assert laid_out(released) == {
        "save": [("build-compare", None)],
        "grading": [
            ("solution", (r1, r2, r3, r4)),
            ("compare", (r1, r2, r3, r4)),
        ],
    }


def test_a_plan_a_release_moves_nothing_in_holds_no_released_split(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(islands(primitives))

    assert plan.released is None
    assert plan.for_split(True) is plan


def test_moving_what_a_release_shows_changes_no_grading(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    before = ok(islands(primitives))
    after = ok(islands(primitives, RELEASING))

    assert run_plan_changes(before, after) == ()


# A value's program

PROGRAM_YAML = "programs/mean/program.yaml"


def mean(primitives: Mapping[str, PrimitiveDeclaration], task: str = MEAN) -> RunPlanCheck:
    workflow, files = built_in("unicon/classic@v6")
    return planned(
        primitives, task, workflow, files, MEAN_PATHS, manifests={PROGRAM_YAML: MEAN_MANIFEST}
    )


def test_a_values_program_compiles_at_the_save_and_runs_in_the_score_run(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(mean(primitives))
    r1, r2, r3, r4 = ids(plan, 1, 2, 3, 4)

    assert laid_out(plan)["save"] == [
        ("build-compare", None),
        ("build-mean", None),
    ]
    assert laid_out(plan)["score"] == [("exec-mean", None)]
    assert all(step != "exec-mean" for step, _ in laid_out(plan)["grading"])
    built, ran = plan.steps["build-mean"], plan.steps["exec-mean"]
    assert (built.class_, built.boxes) == ("save_once", 1)
    assert set(built.outputs) == {"log", "outcome"}
    assert built.value is not None and (built.value.name, built.value.report) == ("mean", None)
    assert built.inputs == {
        "source": Several((TaskFile("programs/mean/"),)),
        "language": Plain("python"),
    }
    assert (ran.class_, ran.boxes) == ("grading_once", 1)
    assert ran.value is not None and (ran.value.name, ran.value.report) == ("mean", "mean")
    assert ran.outputs["mean"] == "number"
    # The run compiles the folder again, from the machine's cache when the
    # build at the save ran there.
    assert ran.inputs == {
        "program": Several((TaskFile("programs/mean/"),)),
        "language": Plain("python"),
        "data": NamedFiles({"runs.json": RunsFile((r1, r2, r3, r4))}),
        "manifest": TaskFile(PROGRAM_YAML),
        "memory_limit": Plain(256),
    }
    assert {"programs/mean/mean.py", PROGRAM_YAML} <= set(plan.task_files)
    # The program's box holds its memory limit, the program, its manifest
    # and 16 KB a run; the step compiles once before it runs.
    assert held(plan, "exec-mean", "score").limits.memory_mb >= 256 + exec_room_mb()
    assert held(plan, "exec-mean", "score").limits.time_ms == 2 * 2000 + 3000 + 40000


def test_a_values_program_runs_in_the_score_run_when_its_value_is_shown_during_the_contest(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    shown = MEAN.replace(
        "values: [sample_score, sample_time]", "values: [sample_score, sample_time, mean]"
    ).replace("total, mean]", "total]")

    plan = ok(mean(primitives, shown))

    assert laid_out(plan)["score"] == [("exec-mean", None)]


def test_a_values_program_under_after_release_runs_in_the_score_run_once_released_too(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    released = MEAN.replace(
        "      values: [st1, st2, total, mean]\n", "      values: [st1, st2, total]\n"
    ).replace(ISLANDS_AFTER, ISLANDS_AFTER + "    after_release:\n      values: [mean]\n")

    plan = ok(mean(primitives, released))

    assert laid_out(plan)["score"] == [("exec-mean", None)]
    assert plan.released is not None


def test_a_workflow_step_named_as_a_values_program_step_is_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    workflow, files = built_in("unicon/classic@v6")
    workflow = workflow.replace("id: compare", "id: build-mean").replace(
        "steps.compare.", "steps.build-mean."
    )
    found = planned(
        primitives,
        MEAN,
        workflow,
        {**files, "request.yaml": workflow.encode()},
        MEAN_PATHS,
        manifests={PROGRAM_YAML: MEAN_MANIFEST},
    )

    assert refused(found) == {
        "scoring.values.mean": [
            "The workflow has a step called build-mean, the name mean's program step takes. "
            "Rename the value or the step."
        ]
    }


# Checks


CHECKED = ISLANDS.replace(
    "submissions:",
    """checks:
  - submit: {code: checks/good}
    expect: {total: 100}
  - submit: {code: checks/empty, language: python}
    expect: {total: 0}
  - submit: {code: checks/slow}
    expect: {st1: 1, st2: 0}
submissions:""",
)
CHECKED_PATHS = ISLANDS_PATHS | {
    "checks/good/main.cpp",
    "checks/empty/main.py",
    "checks/slow/main.cpp",
}


def checked(
    primitives: Mapping[str, PrimitiveDeclaration], task: str = CHECKED, **kw: Any
) -> RunPlanCheck:
    workflow, files = built_in("unicon/classic@v6")
    return planned(primitives, task, workflow, files, CHECKED_PATHS, **kw)


def test_each_check_is_graded_at_the_save_by_copies_of_the_graded_steps(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(checked(primitives))
    r1, r2, r3, r4 = ids(plan, 1, 2, 3, 4)
    copies = [f"c{index}-{step}" for index in (1, 2, 3) for step in ("solution", "compare")]
    every = (r1, r2, r3, r4)

    # The diff script is built once for the publication and the checks; each
    # check's copy of solution compiles the check's code with its runs.
    assert laid_out(plan)["save"] == [
        ("build-compare", None),
        *[(name, every) for name in copies],
    ]
    assert laid_out(plan)["grading"] == laid_out(ok(islands(primitives)))["grading"]
    assert {name: plan.steps[name].class_ for name in copies[:2]} == {
        "c1-solution": "save_per_run",
        "c1-compare": "save_per_run",
    }
    assert plan.steps["c2-solution"].check is not None
    assert (plan.steps["c2-solution"].check.index, plan.steps["c2-solution"].check.of) == (
        2,
        "solution",
    )
    # The check's files and values stand where the contestant's would be, and
    # each copy reads the copies of what its step reads.
    assert (plan.steps["c2-solution"].items or {})[r3].inputs == {
        "program": Several((TaskFile("checks/empty/"),)),
        "language": Plain("python"),
        "data": NamedFiles({"input": TaskFile("tests/3.in")}),
        "cpu_time_limit": Plain(2),
        "memory_limit": Plain(256),
    }
    solution = plan.steps["c1-solution"].items or {}
    assert (solution[r3].inputs["program"], solution[r3].inputs["language"]) == (
        Several((TaskFile("checks/good/"),)),
        Plain("cpp"),
    )
    compare = plan.steps["c3-compare"].items or {}
    assert compare[r3].inputs["program"] == Several((WorkflowFile("diff/", 0),))
    data = compare[r3].inputs["data"]
    assert isinstance(data, NamedFiles)
    assert data.files["output"] == FromStep("c3-solution", "output")
    assert plan.checks() == (1, 2, 3)


def test_a_file_only_a_check_reads_is_copied_but_never_a_grading_change(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    plan = ok(checked(primitives))
    plain = ok(islands(primitives))
    fewer = ok(
        checked(
            primitives,
            CHECKED.split("  - submit: {code: checks/slow}")[0]
            + "submissions:"
            + CHECKED.split("submissions:")[1],
        )
    )

    assert "checks/good/main.cpp" in plan.task_files
    assert plan.task_paths() == plain.task_paths()
    assert run_plan_changes(plain, plan) == ()
    assert run_plan_changes(plan, fewer) == ()


def test_a_check_giving_more_than_the_contestant_may_is_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    found = checked(primitives, sizes={"checks/slow/main.cpp": 2 * 1048576})

    assert refused(found) == {
        "checks[2].submit.code": [
            "checks/slow/ holds 2097152 bytes, more than the 1048576 the contestant may give "
            "as code."
        ]
    }


def test_a_checks_part_is_measured_against_the_most_that_part_may_hold(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    task = TITLED.replace("{title: Small grid}", "{title: Small grid, max_size: 1MB}") + (
        "checks:\n  - submit: {route: [checks/1.out, checks/2.out]}\n    expect: {total: 2}\n"
    )
    paths = TOUR_PATHS | {"checks/1.out", "checks/2.out"}

    def saved(small: int, big: int) -> RunPlanCheck:
        sizes = {"checks/1.out": small * 1024 * 1024, "checks/2.out": big * 1024 * 1024}
        return planned(primitives, task, TOUR, TOUR_FILES, paths, sizes=sizes)

    assert ok(saved(1, 20)).checks() == (1,)
    assert refused(saved(5, 60)) == {
        "checks[0].submit.route": [
            "checks/1.out holds 5242880 bytes, more than the 1048576 the contestant may give "
            "as part 1 of route.",
            "checks/2.out holds 62914560 bytes, more than the 52428800 the contestant may give "
            "as part 2 of route.",
        ]
    }


def _long_keyed(stem: str) -> tuple[str, frozenset[str]]:
    """CHECKED with 16 more runs whose files' names start with `stem`, 20 in
    all, as many as a failed check keeps."""
    runs = "".join(
        f"  - {{input: tests/{stem}{n}.in, answer: tests/{stem}{n}.ans}}\n" for n in range(5, 21)
    )
    task = CHECKED.replace(
        "  - {answer: tests/4.ans, input: tests/4.in}\n",
        "  - {answer: tests/4.ans, input: tests/4.in}\n" + runs,
    ).replace("time_limit: 2", "time_limit: 0.1")
    paths = CHECKED_PATHS | {
        f"tests/{stem}{n}.{end}" for n in range(5, 21) for end in ("in", "ans")
    }
    return task, paths


def test_checks_that_could_keep_more_than_their_room_of_the_result_are_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    workflow, files = built_in("unicon/classic@v6")
    task, paths = _long_keyed("a" * 1000)
    within = planned(primitives, task, workflow, files, paths)
    task, paths = _long_keyed("/".join(["a" * 200] * 20))
    over = planned(primitives, task, workflow, files, paths)

    assert ok(within).checks() == (1, 2, 3)
    # Each failed check keeps 20 runs, each key over 8000 bytes long.
    [message] = refused(over)["checks"]
    assert message.startswith("A failed check keeps up to 20 of its runs in the save's result,")
    assert message.endswith(f"more than the {CHECKS_ROOM} they may. Give fewer checks.")


def _run(number: int, score: int) -> dict[str, Any]:
    ref = {"output": "0" * 8 + "-0000-0000-0000-" + "0" * 12, "name": "verdict"}
    return {
        "id": f"r{number}",
        "key": {"input": f"tests/{number}.in", "answer": f"tests/{number}.ans"},
        "reports": {"score": score, "time_ms": 1234, "memory_kb": 65536},
        "texts": {"verdict": ref, "note": ref, "detail": ref},
    }


def _check_entry(scores: list[int], passed: bool) -> dict[str, Any]:
    """A check's entry of a save's result over runs scoring `scores`, each
    with three texts."""
    return {
        "runs": [_run(number, score) for number, score in enumerate(scores, 1)],
        "once": {"reports": {}, "outcomes": {}, "texts": {}, "steps": {"compile": "finished"}},
        "error": None,
        "passed": passed,
        "failing": [] if passed else [f"st{n} is 0, not 1." for n in range(20)],
    }


def test_three_checks_over_a_thousand_runs_keep_few_enough_runs_to_fit_the_result() -> None:
    entries = [
        _check_entry([1] * 1000, True),
        _check_entry([0 if number % 7 == 0 else 1 for number in range(1, 1001)], False),
        _check_entry([0] * 1000, False),
    ]
    whole = {"schema_version": 6, "runs": [], "checks": entries}
    assert len(exact_json.dumps(whole)) > RESULT_MAX

    for entry in entries:
        keep_runs(entry)

    keys = [{"input": f"tests/{n}.in", "answer": f"tests/{n}.ans"} for n in range(1, 1001)]
    assert len(exact_json.dumps(whole)) <= RESULT_MAX
    for entry in entries:
        assert len(exact_json.dumps(entry)) <= check_room(keys, 3, 3)
    passed, failed, slow = entries
    assert passed["runs"] == []
    # A failed check keeps its first runs, in the task's order.
    for entry in (failed, slow):
        assert [run["id"] for run in entry["runs"]] == [f"r{n}" for n in range(1, 21)]
    assert len(slow["runs"]) == RUNS_KEPT


CARTPOLE_CHECKED = (
    CARTPOLE_TASK + "checks:\n  - submit: {weights: checks/w.bin}\n    expect: {reward: 1}\n"
)


def _cartpole_named(
    primitives: Mapping[str, PrimitiveDeclaration], step: str, name: str
) -> RunPlanCheck:
    """The cartpole task, with a check, over its workflow with the step
    `step` named `name`."""
    workflow = CARTPOLE.replace(f"  - id: {step}\n", f"  - id: {name}\n").replace(
        f"steps.{step}.", f"steps.{name}."
    )
    files = {**CARTPOLE_FILES, "request.yaml": workflow.encode()}
    return planned(primitives, CARTPOLE_CHECKED, workflow, files, CARTPOLE_PATHS | {"checks/w.bin"})


def test_a_check_whose_copy_takes_a_step_s_name_is_refused(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    # Only the steps graded per submission are copied, the episode as
    # c1-episode; the runner's build at the save is not.
    plan = ok(_cartpole_named(primitives, "episode", "e" * 38))
    assert plan.checks() == (1,)
    assert {name for name, step in plan.steps.items() if step.check is not None} == {
        "c1-" + "e" * 38
    }
    workflow, files = built_in("unicon/classic@v6")
    renamed = workflow.replace("id: compare", "id: c1-solution").replace(
        "steps.compare.", "steps.c1-solution."
    )
    found = planned(
        primitives, CHECKED, renamed, {**files, "request.yaml": renamed.encode()}, CHECKED_PATHS
    )
    assert refused(found) == {
        "checks[0]": [
            "Unicon names this check's copy of a step c1-solution, which the workflow's step of "
            "that name already takes. Remove the check, or rename that step."
        ]
    }


def test_checks_taking_the_save_past_the_wall_are_refused_at_checks(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    slow = CHECKED.replace("time_limit: 2", "time_limit: 100")

    # Each grading pipeline holds two runs of 100 s, but the save holds
    # every run of each of three checks.
    ok(islands(primitives, ISLANDS.replace("time_limit: 2", "time_limit: 100")))
    assert refused(checked(primitives, slow)) == {
        "checks": [
            "The save's steps and its checks take 50 minutes, but a pipeline may take at most "
            "25. Give fewer checks."
        ]
    }


OWN = own_set(None)
"""The set of a workflow that names no packages of its own."""


def _sets(**languages: dict[str, str]) -> EnvironmentLock:
    """A lock of each set's languages, each by the packages it asks for."""
    return EnvironmentLock(
        sets={
            key: {
                platform: {
                    language: LanguageLock(
                        asked={"packages": [package]},
                        picked=f"{language} 1",
                        fingerprint=package[0] * 64,
                    )
                    for language, package in asked.items()
                }
                for platform in PLATFORMS
            }
            for key, asked in languages.items()
        }
    )


def _environment(step: RunStep) -> dict[str, Locked]:
    inputs = (
        step.inputs if step.inputs is not None else next(iter((step.items or {}).values())).inputs
    )
    environment = inputs["environment"]
    assert isinstance(environment, LockedSet) and environment.lock is not None
    assert set(environment.lock.sets) == {environment.name}
    return environment.lock.sets


def test_each_program_gets_its_sets_lock_of_only_its_languages(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    # The contestant's code reads the task's set; the workflow's own checker
    # reads the workflow's, keyed by what it asks for.
    lock = _sets(**{TASK_SET: {"cpp": "a", "python": "b"}, OWN: {"python": "c"}})
    cpp = ISLANDS.replace("options: [cpp, python]", "options: [cpp]")
    plan = ok(islands(primitives, cpp, environment=lock))
    solution, compare = _environment(plan.steps["solution"]), _environment(plan.steps["compare"])
    assert set(solution) == {TASK_SET} and set(compare) == {OWN}
    for platform in PLATFORMS:
        assert set(solution[TASK_SET][platform]) == {"cpp"}
        assert compare[OWN][platform]["python"].asked == {"packages": ["c"]}


def _solved_for(lock: EnvironmentLock, cuda: int | None) -> EnvironmentLock:
    """`lock` with every language solved for `cuda`."""
    return EnvironmentLock(
        sets={
            key: {
                platform: {
                    name: each.model_copy(update={"cuda": cuda}) for name, each in languages.items()
                }
                for platform, languages in locked.items()
            }
            for key, locked in lock.sets.items()
        }
    )


def test_a_gpu_grading_asks_for_the_cuda_its_packages_were_solved_for(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    lock = _sets(**{TASK_SET: {"cpp": "a", "python": "b"}, OWN: {"python": "c"}})
    plan = ok(islands(primitives, environment=_solved_for(lock, 13)))
    grading = plan.pipeline("grading")
    limits = grading[0].limits.model_copy(update={"gpus": 1})
    gpu = (grading[0].model_copy(update={"limits": limits}), *grading[1:])

    assert plan.cuda == 13
    assert plan.ask(gpu).cuda == 13
    assert plan.ask(grading).cuda is None
    assert ok(islands(primitives, environment=lock)).cuda is None


async def test_a_lock_matches_only_a_task_that_uses_a_gpu_as_it_was_solved() -> None:
    asked = {TASK_SET: Environment.model_validate({"python": {"packages": ["b"]}})}
    async with FakePackages().prepare(asked, cap=2**30) as cpu:
        pass
    async with FakePackages().prepare(asked, cap=2**30, cuda=12) as gpu:
        pass

    assert matching(cpu.lock, asked, None) == cpu.lock
    assert matching(cpu.lock, asked, 13) is None
    assert matching(gpu.lock, asked, 13) == gpu.lock
    assert matching(gpu.lock, asked, None) is None


def test_changing_the_tasks_python_packages_keeps_the_checkers_lock_identical(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    def locked(python: str) -> EnvironmentLock:
        return _sets(**{TASK_SET: {"cpp": "a", "python": python}, OWN: {"python": "c"}})

    text = ISLANDS.replace("options: [cpp, python]", "options: [cpp]")
    before = ok(islands(primitives, text, environment=locked("b")))
    after = ok(islands(primitives, text, environment=locked("d")))
    assert before.steps["solution"] == after.steps["solution"]
    assert before.steps["compare"] == after.steps["compare"]
    changed = ok(islands(primitives, ISLANDS, environment=locked("d")))
    assert (
        changed.steps["solution"]
        != ok(islands(primitives, ISLANDS, environment=locked("b"))).steps["solution"]
    )


def test_each_set_asks_for_its_programs_languages(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    from unicon.domain.definitions import Form
    from unicon.domain.run_plan.environment_plan import asked_of, languages_in, sets_of
    from unicon.domain.run_task.models import ContestantInput
    from unicon.domain.types import Type

    built = ok(islands(primitives))
    entry = ContestantInput("language", Type.ENUM, ("cpp", "python"), Form())
    assert sets_of(built, {"language": entry}) == {TASK_SET: {"cpp", "python"}, OWN: {"python"}}
    notebook = ContestantInput("language", Type.ENUM, ("cpp", "ipynb"), Form())
    assert languages_in(
        built, {"language": FromContestant("language")}, {"language": notebook}
    ) == {
        "cpp",
        "python",
    }
    assert languages_in(built, {"language": Plain("ipynb")}, {}) == {"python"}
    # The workflow names no packages of its own, so its set asks only for Python.
    task = Environment.model_validate({"python": {"packages": ["numpy"]}})
    asked = asked_of(built, task, {"language": entry})
    assert asked[TASK_SET].requirements() == {"cpp": {}, "python": {"packages": ["numpy"]}}
    assert asked[OWN].requirements() == {"python": {}}


def test_a_workflows_own_set_is_found_after_exec_moves_to_a_newer_node(
    primitives: dict[str, PrimitiveDeclaration], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its `main.yml` names the set as it was when the version was saved."""
    from unicon.domain.run_plan.environment_plan import asked_of

    named = Environment.model_validate({"typescript": {"version": "6.0"}})
    built = ok(islands(primitives))
    plan = built.model_copy(
        update={"workflow": built.workflow.model_copy(update={"environment": named})}
    )
    saved = own_set(named)
    offer_only(monkeypatch, "javascript", "99")

    assert asked_of(plan, None, {})[saved].requirements() == {
        "python": {},
        "typescript": {"version": "6.0", "packages": ["@types/node@99"]},
    }


def test_each_of_a_steps_programs_is_one_program_of_its_own_set() -> None:
    from unicon.domain.run_plan.environment_plan import programs_in

    contestant: Inputs = {"language": Plain("cpp")}
    judge: Inputs = {"language": Plain("python")}
    linked = Programs({"contestant": contestant, "judge": judge})
    assert list(programs_in({"programs": linked})) == [contestant, judge]


DETECT = "values:\n  language: {type: outcome, outcomes: {python: green, cpp: blue}}\n"
"""What a program that tells the language of the contestant's code says it
writes."""
DETECTED = """\
inputs:
  code: folder
  input: file
steps:
  - id: detect
    use: unicon/exec
    with:
      program: ["${{ workflow.detect/ }}"]
      language: python
      manifest: ${{ workflow.program.yaml }}
      data: {code: "${{ inputs.code }}"}
      memory_limit: 256
  - id: run
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: "${{ steps.detect.language }}"
      data: {input.txt: "${{ inputs.input }}"}
      memory_limit: 256
outputs:
  score: ${{ steps.run.time_ms }}
"""
DETECTED_TASK = LINKED_TASK.replace("  grader: grader/\n", "")


def _detect_files(manifest: str) -> dict[str, bytes]:
    return {
        "request.yaml": DETECTED.encode(),
        "detect/detect.py": b"",
        "program.yaml": manifest.encode(),
    }


def detected(
    primitives: Mapping[str, PrimitiveDeclaration], manifest: str = DETECT, **kw: Any
) -> RunPlanCheck:
    return planned(
        primitives,
        DETECTED_TASK,
        DETECTED,
        _detect_files(manifest),
        LINKED_PATHS - {"grader/grader.h"},
        **kw,
    )


def test_a_language_another_step_gives_asks_only_for_the_words_it_lists(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    from unicon.domain.run_plan.environment_plan import sets_of

    # detect runs the workflow's own Python program, from its own set.
    assert sets_of(ok(detected(primitives)), {}) == {TASK_SET: {"cpp", "python"}, OWN: {"python"}}
    lock = _sets(**{TASK_SET: {"cpp": "a", "java": "b", "python": "c"}})
    run = _environment(ok(detected(primitives, environment=lock)).steps["run"])
    assert all(set(languages) == {"cpp", "python"} for languages in run[TASK_SET].values())


def test_a_language_another_step_gives_reserves_only_the_words_it_lists(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """The run's memory follows the languages the detecting step lists, not
    every one exec takes: C++'s build when it may give C++, and the run's
    own 512 MB when it gives only Python, with the program on top."""
    assert held(ok(detected(primitives)), "run").limits.memory_mb == 704 + 64 + 32
    only_python = DETECT.replace(", cpp: blue", "")
    plan = ok(detected(primitives, only_python))
    assert held(plan, "run").limits.memory_mb == 256 + 256 + 32


@pytest.mark.parametrize(
    ("output", "refusal"),
    [
        ("{type: outcome, outcomes: {python: green, cobol: blue}}", ", not cobol."),
        ("{type: text}", "."),
    ],
)
def test_a_language_from_a_step_that_may_give_one_exec_lacks_is_refused(
    primitives: dict[str, PrimitiveDeclaration], output: str, refusal: str
) -> None:
    files = _detect_files(f"values:\n  language: {output}\n")
    checked = check_run_workflow(
        workflow_of(DETECTED), primitives, WorkflowFiles(frozenset(files), files)
    )
    (problem,) = checked.problems
    assert problem["path"] == ("steps", 1, "with", "language")
    assert problem["message"].startswith("This takes one of ")
    assert problem["message"].endswith(refusal)


DUEL = """\
inputs:
  first: folder
  first_language: {type: enum, options: [cpp, kotlin]}
  second: folder
  second_language: {type: enum, options: [cpp, kotlin]}
steps:
  - id: first
    use: unicon/exec
    with:
      program: ["${{ inputs.first }}"]
      language: ${{ inputs.first_language }}
      memory_limit: 64
  - id: second
    use: unicon/exec
    with:
      program: ["${{ inputs.second }}"]
      language: ${{ inputs.second_language }}
      memory_limit: 64
links: [first <-> second]
outputs:
  moves: ${{ steps.first.time_ms }}
"""
"""Two contestant programs side by side, each in a language of its own."""
DUEL_TASK = """\
name: Duel
workflow: acme/duel@v1
inputs:
  first: contestant
  first_language: {contestant: {options: [cpp, kotlin], default: cpp}}
  second: contestant
  second_language: {contestant: {options: [cpp], default: cpp}}
scoring:
  values:
    moves: {block: max, over: {runs: all}, of: {run: [all, moves]}}
  show:
    always:
      values: [moves]
"""


def test_a_regrade_keeps_the_most_memory_when_one_followed_input_is_no_longer_offered(
    primitives: dict[str, PrimitiveDeclaration],
) -> None:
    """A C++ first program reserves less than the plan's most, unless the
    second is in a language the task no longer offers."""
    files = {"request.yaml": DUEL.encode()}
    plan = ok(planned(primitives, DUEL_TASK, DUEL, files, frozenset({"task.yaml"})))
    most = held(plan, "first+second").limits.memory_mb

    def reserved(first: str, second: str) -> int:
        inputs = {"first_language": {"value": first}, "second_language": {"value": second}}
        return held(plan.chosen(inputs), "first+second").limits.memory_mb

    assert reserved("cpp", "cpp") < most
    assert reserved("cpp", "kotlin") == most

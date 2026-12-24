"""A task whose workflow holds boxes: it saves and plans as the flat classic
task does, but for step keys and pins.
"""

from collections.abc import Mapping

import pytest

from tests.conftest import offer_only
from tests.services.conftest import Acme, checked, make_task, write_contest
from tests.services.test_read_artifacts import Islands, _grading
from tests.services.test_run_task_saves import DRAFT, ISLANDS_DATA, _plan
from tests.services.test_workflow_boxes import JUDGE, OUTER, SOLVE
from tests.test_run_task import ISLANDS
from unicon.db.tables import Grading
from unicon.domain.ci_files.task_file import GRADE_PATH, SAVE_PATH
from unicon.domain.content import Edit
from unicon.domain.environment.tools import languages
from unicon.domain.errors import ConfirmationRequired
from unicon.domain.grading import GradingStatus
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId, WorkflowId
from unicon.domain.run_plan import run_plan_changes, steps_run_again
from unicon.domain.yaml_models import load_mapping, path_text
from unicon.runtime.setup import Setup
from unicon.services.publications import contestant_view, planning
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import Draft, Published
from unicon.testing import (
    CLASSIC,
    head_request,
    job_ports,
    prepared,
    save_task,
    workflow_files,
)

TASK = ISLANDS.replace("unicon/classic@v6", "bob/outer@v1")
BANNER = OUTER.replace(
    "steps:\n  - id: solve\n",
    "steps:\n"
    "  - id: banner\n"
    "    use: unicon/exec\n"
    "    with:\n"
    '      program: ["${{ inputs.code }}"]\n'
    "      language: ${{ inputs.language }}\n"
    "      data:\n"
    "        input: ${{ inputs.input }}\n"
    "      cpu_time_limit: ${{ inputs.time_limit }}\n"
    "      memory_limit: ${{ inputs.memory_limit }}\n"
    "  - id: solve\n",
).replace("output: ${{ steps.solve.output }}", "output: ${{ steps.banner.output }}")
JUDGE_TAINTED = """\
inputs:
  code: {type: folder}
  grader: {type: file}
steps:
  - id: compare
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        grader: ${{ inputs.grader }}
      cpu_time_limit: 1
      memory_limit: 64
outputs:
  output: ${{ steps.compare.output }}
"""
OUTER_TAINTED = """\
inputs:
  code: {type: folder, title: Solution}
  grader: {type: file, title: Grader}
  input: {type: file, title: Input}
steps:
  - id: judge
    use: bob/judge@v1
    with:
      code: ${{ inputs.code }}
      grader: ${{ inputs.grader }}
  - id: run
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: python
      data:
        input: ${{ inputs.input }}
        judged: ${{ steps.judge.output }}
      cpu_time_limit: 1
      memory_limit: 64
outputs:
  time_ms: ${{ steps.run.time_ms }}
"""
TAINTED_TASK = """\
name: Linked
workflow: bob/outer@v1
inputs:
  code: contestant
  grader: grader/grader.h
runs:
  - {input: samples/1.in}
  - {input: tests/2.in}
scoring:
  groups:
    shown: {input: [samples/1.in]}
  values:
    fast: {block: max, over: {runs: shown}, of: {run: [shown, time_ms]}}
  show:
    always:
      runs: [{of: shown, fields: [input, time_ms]}]
    after_deadline:
      values: [fast]
      runs: [{of: all, fields: [time_ms]}]
"""
SLOW = """\
inputs:
  code: {type: folder}
  input: {type: file}
  time_limit: {type: number}
steps:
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
SLOW_OUTER = """\
inputs:
  code: {type: folder, title: Solution}
  input: {type: file, title: Input}
  time_limit: {type: number, title: Time limit, unit: seconds}
steps:
  - id: run
    use: bob/slow@v1
    with:
      code: ${{ inputs.code }}
      input: ${{ inputs.input }}
      time_limit: ${{ inputs.time_limit }}
outputs:
  time_ms: ${{ steps.run.time_ms }}
"""
SLOW_TASK = """\
name: Slow
workflow: bob/outer@v1
inputs:
  code: contestant
  time_limit: 400
runs:
  - {input: tests/1.in}
  - {input: tests/2.in}
scoring:
  show:
    after_deadline:
      runs: [{of: all, fields: [time_ms]}]
"""


DIFF = {name: CLASSIC[name] for name in ("diff/diff.py", "diff/program.yaml")}
"""The classic's diff script."""


async def _public(
    acme: Acme, name: str, text: str, extra: Mapping[str, bytes] | None = None, version: str = "v1"
) -> WorkflowId:
    made = await acme.fake.workflows.create_workflow(
        PLATFORM,
        "bob",
        name,
        workflow_files(text, **(extra or {})),
    )
    await acme.fake.workflows.create_workflow_version(PLATFORM, made, version)
    return made


async def _publish(
    setup: Setup, acme: Acme, name: str, text: str, files: Mapping[str, bytes]
) -> tuple[TaskId, Published]:
    await write_contest(acme.fake, DRAFT)
    task = await make_task(setup, acme, name)
    head = await acme.fake.content.list_files(PLATFORM, task)
    edits = {
        "task.yaml": Edit(text.encode(), head.tokens.get("task.yaml")),
        **{path: Edit(content, None) for path, content in files.items()},
    }
    try:
        found = await save_task(setup, acme.ada, task, edits, confirm=True)
    except ConfirmationRequired as asked:
        found = await save_task(
            setup, acme.ada, task, edits, confirm=True, asked=asked.extra["asked"]
        )
    found = await prepared(setup, acme.ada, task, found)
    assert isinstance(found, Published), found
    return task, found


async def _classic(
    setup: Setup, acme: Acme, name: str = "boxed", judge: str = JUDGE
) -> tuple[TaskId, Published]:
    await _public(acme, "solve", SOLVE)
    await _public(acme, "judge", judge, DIFF)
    await _public(acme, "outer", OUTER)
    return await _publish(setup, acme, name, TASK, ISLANDS_DATA)


async def _published(setup: Setup, task: TaskId) -> planning.PlannedTask:
    async with setup.unit_of_work() as ctx:
        latest = (await ctx.adapters.workspaces.list_publications(task))[-1]
        return await planning.published_at(ctx, task, latest.version)


async def test_a_boxed_classic_task_saves_and_plans_as_the_flat_one(
    setup: Setup, acme: Acme, spring: str
) -> None:
    task, _ = await _classic(setup, acme)

    plan = await _plan(setup, task)
    # The checker's build is the save, and its compare the grading, so one
    # box's checker is checked at the save and run in the grading.
    assert [step.step for step in plan.pipeline("save")] == ["build-judge/compare"]
    assert [step.step for step in plan.pipeline("grading")] == ["solve/solution", "judge/compare"]
    assert [pin.ref for pin in plan.inner_workflows] == ["bob/solve@v1", "bob/judge@v1"]
    assert plan.workflow.files == {}
    assert set(plan.inner_workflows[1].files) == {"diff/diff.py", "diff/program.yaml"}
    # The build reads the checker from the judge's pin; the grading's steps
    # read their own version's files.
    built = await job_ports(setup, task, SAVE_PATH, "build-judge.compare")
    assert (built["source/0"], built["language"]) == ({"workflow": "/diff/", "pin": 2}, "python")
    grade = (await setup.adapters.content.read_file(PLATFORM, task, GRADE_PATH)).content
    given = load_mapping(GRADE_PATH, grade)["jobs"]["grade"]["with"]
    assert (given["code"], given["language"]) == (
        '{"contestant": "code"}',
        '{"contestant": "language"}',
    )
    assert plan.reports["score"].step == "judge/compare"
    (publication,) = await acme.fake.workspaces.list_publications(task)
    assert set(publication.workflows) == {"bob/outer", "bob/solve", "bob/judge"}


async def test_taint_through_a_box_names_the_flat_step(
    setup: Setup, acme: Acme, spring: str
) -> None:
    await _public(acme, "judge", JUDGE_TAINTED)
    await _public(acme, "outer", OUTER_TAINTED)
    await write_contest(acme.fake, DRAFT)
    task = await make_task(setup, acme, "linked")
    head = await acme.fake.content.list_files(PLATFORM, task)
    found = await save_task(
        setup,
        acme.ada,
        task,
        {
            "task.yaml": Edit(TAINTED_TASK.encode(), head.tokens.get("task.yaml")),
            "grader/grader.h": Edit(b"int grade();\n", None),
            "samples/1.in": Edit(b"1\n", None),
            "tests/2.in": Edit(b"2\n", None),
        },
    )

    assert isinstance(found, Draft), found
    assert any("judge/compare" in error["message"] for error in found.errors)


async def test_a_step_added_at_the_top_keeps_the_others_and_a_regrade_runs_every_step(
    setup: Setup, acme: Acme, spring: str
) -> None:
    # Nothing is reused, so the regrade runs every graded step, not
    # only the ones that read the new one.
    task, _ = await _classic(setup, acme)
    was = await _published(setup, task)
    repo = acme.fake.state.repos[("bob", "outer.workflow")]
    acme.fake.state.commit(repo, workflow_files(BANNER), "banner", 8)
    await acme.fake.workflows.create_workflow_version(PLATFORM, WorkflowId("bob/outer"), "v2")
    await _publish_over(setup, acme, task, TASK.replace("bob/outer@v1", "bob/outer@v2"))

    now = await _published(setup, task)
    before, plan = was.plan, now.plan
    assert steps_run_again(plan) == ("banner", "solve/solution", "judge/compare")
    changes = run_plan_changes(before, plan)
    assert "The step banner was added." in changes
    assert not {
        f"The inputs of the step {step} changed."
        for step in ("solve/solution", "build-judge/compare")
    } & {*changes}
    assert [step.step for step in plan.pipeline("grading")] == [
        "banner",
        "solve/solution",
        "judge/compare",
    ]
    assert set(plan.steps) == set(before.steps) | {"banner"}


async def test_a_new_inner_version_asks_first_and_names_that_workflow(
    setup: Setup, acme: Acme, spring: str
) -> None:
    task, published = await _classic(setup, acme)
    await checked(setup, task)
    row = await _grading(setup, acme, Islands(task, published.publication, WorkflowId("bob/outer")))
    async with setup.unit_of_work() as ctx:
        found = await ctx.db.get(Grading, row)
        assert found is not None
        found.status = GradingStatus.DONE
    judge = acme.fake.state.repos[("bob", "judge.workflow")]
    changed = dict(DIFF)
    changed["diff/diff.py"] += b"# moved\n"
    acme.fake.state.commit(judge, workflow_files(JUDGE, **changed), "moved", 8)
    await acme.fake.workflows.create_workflow_version(PLATFORM, WorkflowId("bob/judge"), "v2")
    outer = OUTER.replace("bob/judge@v1", "bob/judge@v2")
    repo = acme.fake.state.repos[("bob", "outer.workflow")]
    acme.fake.state.commit(repo, workflow_files(outer), "judge", 8)
    await acme.fake.workflows.create_workflow_version(PLATFORM, WorkflowId("bob/outer"), "v2")
    head = await acme.fake.content.list_files(PLATFORM, task)
    edits = {
        "task.yaml": Edit(
            TASK.replace("bob/outer@v1", "bob/outer@v2").encode(), head.tokens["task.yaml"]
        )
    }

    with pytest.raises(ConfirmationRequired) as asked:
        await save_task(setup, acme.ada, task, edits)

    assert task_save.PIN_MOVED in asked.value.detail
    assert any("bob/judge@v2" in change for change in asked.value.extra["changes"])


async def test_an_inner_workflow_of_a_version_exec_no_longer_offers_is_refused_at_a_save(
    setup: Setup, acme: Acme, spring: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = f"{{python: {{version: '{languages()['python'].versions[0]}'}}}}"
    task, _ = await _classic(setup, acme, judge=f"environment: {python}\n{JUDGE}")
    await checked(setup, task)
    offer_only(monkeypatch, "python", "99")
    async with setup.unit_of_work() as ctx:
        assert await contestant_view.task(ctx, task) is not None
    head = await acme.fake.content.list_files(PLATFORM, task)
    current = await head_request(setup, task)

    again = await save_task(
        setup, acme.ada, task, {"task.yaml": Edit(current, head.tokens["task.yaml"])}
    )

    assert isinstance(again, Draft), again
    (error,) = again.errors
    assert path_text(error["path"]) == "workflow"
    assert "bob/judge@v1: Python offers 99." in error["message"]


async def test_an_inner_workflow_renamed_under_its_owner_is_refused(
    setup: Setup, acme: Acme, spring: str
) -> None:
    task, _ = await _classic(setup, acme, "renamed")
    await checked(setup, task)
    (publication,) = await acme.fake.workspaces.list_publications(task)
    assert "bob/judge" in publication.workflows
    del acme.fake.state.repos[("bob", "judge.workflow")]
    await _public(acme, "judge", JUDGE, DIFF)
    head = await acme.fake.content.list_files(PLATFORM, task)
    current = await head_request(setup, task)
    again = await save_task(
        setup, acme.ada, task, {"task.yaml": Edit(current, head.tokens["task.yaml"])}
    )

    assert isinstance(again, Draft), again
    assert any(
        path_text(error["path"]) == "workflow"
        and "bob/judge is now a different workflow" in error["message"]
        for error in again.errors
    )


async def test_the_time_ceiling_counts_steps_inside_a_box(
    setup: Setup, acme: Acme, spring: str
) -> None:
    await _public(acme, "slow", SLOW)
    await _public(acme, "outer", SLOW_OUTER)
    await write_contest(acme.fake, DRAFT)
    task = await make_task(setup, acme, "slow")
    head = await acme.fake.content.list_files(PLATFORM, task)
    found = await save_task(
        setup,
        acme.ada,
        task,
        {
            "task.yaml": Edit(SLOW_TASK.encode(), head.tokens.get("task.yaml")),
            "tests/1.in": Edit(b"1\n", head.tokens.get("tests/1.in")),
            "tests/2.in": Edit(b"2\n", None),
        },
    )

    assert isinstance(found, Draft), found
    messages = [error["message"] for error in found.errors]
    assert any("run/solution" in message for message in messages), messages
    assert any("at most 25" in message for message in messages)


async def _publish_over(setup: Setup, acme: Acme, task: TaskId, text: str) -> Published:
    head = await acme.fake.content.list_files(PLATFORM, task)
    edits = {"task.yaml": Edit(text.encode(), head.tokens["task.yaml"])}
    try:
        found = await save_task(setup, acme.ada, task, edits, confirm=True)
    except ConfirmationRequired as asked:
        found = await save_task(
            setup, acme.ada, task, edits, confirm=True, asked=asked.extra["asked"]
        )
    found = await prepared(setup, acme.ada, task, found)
    assert isinstance(found, Published), found
    return found


async def test_a_withdrawn_inner_pin_survives_updating_its_workflows_name(
    setup: Setup, acme: Acme, spring: str
) -> None:
    from tests.services.conftest import checked, signed_in
    from unicon.services import workflows

    task, _ = await _classic(setup, acme, "withdrawn-renamed")
    await checked(setup, task)
    bob = await signed_in(setup, acme.fake, 8)
    await workflows.yank(setup, bob, "bob", "judge", "v1", "Use the next checker")
    repo = acme.fake.state.repos.pop(("bob", "judge.workflow"))
    repo.name = "renamed.workflow"
    acme.fake.state.repos[("bob", "renamed.workflow")] = repo
    outer = acme.fake.state.repo("bob", "outer.workflow")
    acme.fake.state.commit(
        outer,
        workflow_files(OUTER.replace("bob/judge@v1", "bob/renamed@v1")),
        "Use the current workflow name",
        8,
    )
    await workflows.create_version(setup, bob, "bob", "outer", "v2")
    head = await acme.fake.content.list_files(PLATFORM, task)
    current = await head_request(setup, task)
    edits = {
        "task.yaml": Edit(
            current.replace(b"bob/outer@v1", b"bob/outer@v2"), head.tokens["task.yaml"]
        )
    }
    try:
        saved = await save_task(setup, acme.ada, task, edits, confirm=True)
    except ConfirmationRequired as asked:
        saved = await save_task(
            setup, acme.ada, task, edits, confirm=True, asked=asked.extra["asked"]
        )
    saved = await prepared(setup, acme.ada, task, saved)
    assert isinstance(saved, Published), saved

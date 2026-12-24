"""Making a task is a request a manager of its contest makes, done before it
answers: the place with the starter files, its roles, and its entry in
`contest.yaml`; a step that fails undoes what the earlier steps made.
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.services.conftest import (
    SPRING,
    SUM,
    Acme,
    git_host_state,
    make_task,
    organiser,
    publish,
    write_contest,
)
from unicon.domain.ci_files.task_file import GRADE_PATH, read_task
from unicon.domain.content import Edit
from unicon.domain.definitions import (
    STARTER_STATEMENT,
    TASK_FILE,
    parse_contest,
    statement_written,
)
from unicon.domain.errors import Conflict, Forbidden, NotFound, Rejected, Unavailable
from unicon.domain.identity import PLATFORM, User
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.names import Named
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.yaml_models import InvalidDefinition, path_text
from unicon.runtime.setup import Setup
from unicon.services import making, names, tasks
from unicon.services.access import Organiser
from unicon.services.tasks import save as task_save
from unicon.testing import logged, save_task

STEPS = [
    ("content", "create_task"),
    ("content", "secure"),
    ("content", "read_file"),
    ("content", "write_file"),
]
REMOVALS = {"write_file", "delete_place"}

CONTEST_HEAD = (
    "name: Spring 2026\nstart: 2026-10-01T10:00:00Z\nend: 2026-10-01T15:00:00Z\n"
    "state: draft\nvisibility: signed-in\n"
)


async def test_a_contest_manager_makes_the_task_with_its_files(
    setup: Setup, acme: Acme, spring: ContestId
) -> None:
    await acme.fake.orgs.grant_role(8, Scope("acme", "spring"), Role.MANAGER)
    bob = await organiser(setup, acme.fake, 8, Scope("acme", "spring"), Role.MANAGER)
    contest_before = acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"]
    acme.fake.reset_calls()

    made = await tasks.create(setup, bob, spring, "sum", title="Sum of Two")

    assert made == Named(SUM, "sum")
    assert [call.operation for call in acme.fake.calls if call.identity == PLATFORM] == [
        "exists",
        "create_task",
        "secure",
        "read_file",
        "write_file",
    ]
    repo = acme.fake.state.repos[("acme", "spring.sum.task")]
    assert sorted(repo.files) == [GRADE_PATH, "statement.md", "task.yaml"]
    assert read_task(repo.files[TASK_FILE]).request == {"name": "Sum of Two"}
    assert repo.teams == {Scope("acme", "spring"), Scope("acme", "spring", "sum")}
    assert repo.reserved == {""}
    assert repo.rewrites_refused is True
    assert repo.versions == {}
    assert acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"] == (
        contest_before + b"tasks:\n- id: sum\n"
    )
    found = await acme.fake.content.read_file(bob.identity, SUM, "statement.md")
    assert found.content.startswith(b"Write the statement")


async def test_each_new_task_goes_at_the_end_of_the_list_and_a_listed_one_is_left_alone(
    setup: Setup, acme: Acme, spring: ContestId
) -> None:
    await write_contest(
        acme.fake,
        CONTEST_HEAD + "tasks:\n  - id: product\n    marks: 2\n",
    )

    for name in ("product", "sum", "power"):
        await tasks.create(setup, acme.ada, spring, name)

    written = acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"]
    contest = parse_contest(written)
    assert [(entry.id, entry.marks, entry.release_at) for entry in contest.tasks] == [
        ("product", 2, None),
        ("sum", None, None),
        ("power", None, None),
    ]
    assert [contest.label_of(name) for name in ("product", "sum", "power")] == ["A", "B", "C"]


async def test_a_task_a_formula_would_read_as_another_is_not_made(
    setup: Setup, acme: Acme, spring: ContestId
) -> None:
    await tasks.create(setup, acme.ada, spring, "sum-a")

    with pytest.raises(Conflict) as refused:
        await tasks.create(setup, acme.ada, spring, "sum_a")

    assert refused.value.detail == (
        "sum_a reads as sum-a in a formula, where each - is written _. Name the task otherwise."
    )
    written = acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"]
    assert "sum_a" not in [entry.id for entry in parse_contest(written).tasks]


async def test_tasks_made_at_the_same_moment_in_one_contest_are_all_listed(
    setup: Setup, acme: Acme, spring: ContestId, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = acme.fake.content.read_file

    async def slow(*given: Any, **more: Any) -> Any:
        found = await real(*given, **more)
        await asyncio.sleep(0.02)
        return found

    monkeypatch.setattr(acme.fake.content, "read_file", slow)
    made = [f"task-{number}" for number in range(8)]

    await asyncio.gather(*(tasks.create(setup, acme.ada, spring, name) for name in made))

    settings = parse_contest((await real(PLATFORM, spring, "contest.yaml")).content)
    assert {entry.id for entry in settings.tasks} >= {*made}


async def test_a_task_made_in_a_published_contest_opens_and_closes_at_its_end(
    setup: Setup, acme: Acme, spring: ContestId
) -> None:
    await write_contest(acme.fake, CONTEST_HEAD.replace("state: draft", "state: published"))

    await tasks.create(setup, acme.ada, spring, "sum")

    written = acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"]
    (entry,) = parse_contest(written).tasks
    assert entry.release_at == entry.closes == parse_contest(written).end
    assert (entry.marks, entry.due) == (None, None)


async def test_a_contest_yaml_that_does_not_read_is_left_alone_and_the_task_is_made(
    setup: Setup, acme: Acme, spring: ContestId, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    await write_contest(acme.fake, "name: [\n")

    await tasks.create(setup, acme.ada, spring, "sum")

    assert acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"] == b"name: [\n"
    (skipped,) = logged(caplog, "tasks.not_listed")
    assert skipped["task"] == "acme/spring/sum"


async def test_a_task_needs_the_manager_role_at_its_contest(
    setup: Setup, acme: Acme, spring: ContestId
) -> None:
    await acme.fake.orgs.grant_role(8, Scope("acme", "spring"), Role.OBSERVER)
    bob = await organiser(setup, acme.fake, 8, Scope("acme", "spring"))

    with pytest.raises(Forbidden, match="manager role at acme/spring"):
        await tasks.create(setup, bob, spring, "sum")
    assert acme.fake.calls_to("exists") == []


async def test_a_task_in_a_contest_that_is_not_there_is_refused(setup: Setup, acme: Acme) -> None:
    with pytest.raises(NotFound, match="no contest acme/winter"):
        await tasks.create(setup, acme.ada, ContestId("acme/winter"), "sum")
    assert acme.fake.calls_to("create_task") == []


async def test_a_malformed_contest_names_nothing(setup: Setup, acme: Acme) -> None:
    with pytest.raises(NotFound):
        await tasks.create(setup, acme.ada, ContestId("acme"), "sum")


async def test_a_failure_fails_the_request_and_leaves_the_name_free(
    setup: Setup, acme: Acme, spring: ContestId, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*args: Any, **kwargs: Any) -> None:
        raise Unavailable("the git host went away")

    monkeypatch.setattr(acme.fake.content, "secure", down)

    with pytest.raises(Unavailable):
        await tasks.create(setup, acme.ada, spring, "sum")

    async with setup.unit_of_work() as ctx:
        assert await names.task_id(ctx, spring, "sum") is None
    contest = acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"]
    assert b"id: sum" not in contest


@pytest.mark.parametrize(("area", "operation"), STEPS)
async def test_a_failure_at_any_step_removes_what_the_earlier_ones_made_and_the_next_try_works(
    setup: Setup,
    acme: Acme,
    spring: ContestId,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    area: str,
    operation: str,
) -> None:
    caplog.set_level(logging.INFO)
    target = getattr(acme.fake, area)
    original = getattr(target, operation)
    before = git_host_state(acme.fake)

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the git host went away")

    monkeypatch.setattr(target, operation, broken)
    with pytest.raises(Unavailable) as failed:
        await tasks.create(setup, acme.ada, spring, "sum")

    assert failed.value.detail == making.NO_ANSWER
    assert git_host_state(acme.fake) == before
    async with setup.unit_of_work() as ctx:
        assert await names.task_id(ctx, spring, "sum") is None
    assert logged(caplog, "tasks.undo_left") == []
    assert len(logged(caplog, "tasks.undone")) == 1

    monkeypatch.setattr(target, operation, original)
    made = await tasks.create(setup, acme.ada, spring, "sum")

    assert made == Named(SUM, "sum")


async def test_a_commit_that_fails_after_every_step_removes_the_task_and_its_entry(
    setup: Setup, acme: Acme, spring: ContestId, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = git_host_state(acme.fake)

    async def refuse(self: AsyncSession) -> None:
        raise RuntimeError("the database went away at commit")

    monkeypatch.setattr(AsyncSession, "commit", refuse)
    with pytest.raises(RuntimeError, match="went away at commit"):
        await tasks.create(setup, acme.ada, spring, "sum")
    monkeypatch.undo()

    assert [call.operation for call in acme.fake.calls if call.operation in REMOVALS] == [
        "write_file",
        "write_file",
        "delete_place",
    ]
    assert git_host_state(acme.fake) == before
    history = acme.fake.state.repos[("acme", "spring.contest")].history
    assert [(change.message, change.author_id) for change in history[-2:]] == [
        ("Add sum to the contest's tasks", 7),
        ("Take sum out of the contest's tasks", 7),
    ]


async def test_an_entry_an_organiser_changed_since_is_left_and_logged(
    setup: Setup,
    acme: Acme,
    spring: ContestId,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    original = acme.fake.content.write_file

    async def written_then_edited(*args: Any, **kwargs: Any) -> Any:
        version = await original(*args, **kwargs)
        monkeypatch.setattr(acme.fake.content, "write_file", original)
        await write_contest(acme.fake, CONTEST_HEAD + "tasks: []\n# mine\n")
        return version

    async def refuse(self: AsyncSession) -> None:
        raise RuntimeError("the database went away at commit")

    monkeypatch.setattr(acme.fake.content, "write_file", written_then_edited)
    monkeypatch.setattr(AsyncSession, "commit", refuse)
    with pytest.raises(RuntimeError, match="went away at commit"):
        await tasks.create(setup, acme.ada, spring, "sum")
    monkeypatch.undo()

    contest = acme.fake.state.repos[("acme", "spring.contest")].files["contest.yaml"]
    assert contest.endswith(b"# mine\n")
    (left,) = logged(caplog, "tasks.undo_left")
    assert (left["kind"], left["key"], left["error"]) == ("contest_entry", SPRING, "Conflict")
    assert ("acme", "spring.sum.task") not in acme.fake.state.repos


async def test_a_removal_that_fails_is_logged_and_the_steps_own_error_raised(
    setup: Setup,
    acme: Acme,
    spring: ContestId,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def refused(*args: Any, **kwargs: Any) -> Any:
        raise Rejected("the git host said no")

    async def down(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the git host went away")

    monkeypatch.setattr(acme.fake.content, "read_file", refused)
    monkeypatch.setattr(acme.fake.content, "delete_place", down)
    with pytest.raises(Rejected) as failed:
        await tasks.create(setup, acme.ada, spring, "sum")

    assert failed.value.detail == making.SAID[Rejected]
    (left,) = logged(caplog, "tasks.undo_left")
    assert (left["kind"], left["key"], left["task"], left["error"]) == (
        "task",
        SUM,
        SUM,
        "Unavailable",
    )


async def test_a_task_made_in_full_removes_nothing(
    setup: Setup, acme: Acme, spring: ContestId, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    await tasks.create(setup, acme.ada, spring, "sum")

    assert [call for call in acme.fake.calls if call.operation == "delete_place"] == []
    assert logged(caplog, "tasks.undone") == []


async def test_the_tasks_of_a_contest_are_listed_with_whether_the_reader_manages_each(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await tasks.create(setup, acme.ada, SPRING, "product")

    listed = await tasks.list_tasks(setup, acme.ada, SPRING)

    assert listed == (
        tasks.ListedTask("acme/spring/product", "product", may_manage=True),
        tasks.ListedTask(SUM, "sum", may_manage=True),
    )
    (call,) = acme.fake.calls_to("list_tasks")
    assert call.identity == acme.ada.identity


async def test_a_new_task_is_a_draft_with_nothing_wrong_and_no_publication(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    state = await tasks.state(setup, acme.ada, sum_task)

    assert (state.draft, state.errors, state.latest) == (True, (), None)
    assert state.head == acme.fake.state.repos[("acme", "spring.sum.task")].head
    # The starter's placeholder is no statement, and nothing is published.
    assert (state.statement_written, state.head_statement_written) == (False, False)


async def test_a_task_says_whether_its_published_statement_is_written_and_its_heads(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    placeholder = await publish(setup, acme, sum_task)
    published = await tasks.state(setup, acme.ada, sum_task)
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    kept = await save_task(
        setup,
        acme.ada,
        sum_task,
        {"statement.md": Edit(b"Add two numbers.\r\n", head.tokens["statement.md"])},
        keep_as_draft=True,
    )
    drafted = await tasks.state(setup, acme.ada, sum_task)
    written = await save_task(setup, acme.ada, sum_task, {})
    both = await tasks.state(setup, acme.ada, sum_task)
    blank = await acme.fake.content.list_files(PLATFORM, sum_task)
    emptied = await save_task(
        setup, acme.ada, sum_task, {"statement.md": Edit(b"  \n", blank.tokens["statement.md"])}
    )

    assert placeholder.number == 1 and isinstance(kept, task_save.Draft)
    assert (published.statement_written, published.head_statement_written) == (False, False)
    # Written in a draft: the published statement is still the placeholder.
    assert (drafted.statement_written, drafted.head_statement_written) == (False, True)
    assert isinstance(written, task_save.Published) and isinstance(emptied, task_save.Published)
    assert (both.statement_written, both.head_statement_written) == (True, True)
    # A blank statement is no statement either.
    after = await tasks.state(setup, acme.ada, sum_task)
    assert (after.statement_written, after.head_statement_written) == (False, False)
    # A placeholder written over the starter's, spaced otherwise, is still it.
    assert statement_written(b"\nWrite the statement contestants read here.  \r\n") is False
    assert statement_written(None) is False
    assert statement_written(STARTER_STATEMENT + b"Add two numbers.\n") is True


async def test_what_a_task_misses_is_its_statement_and_each_part_its_save_refuses(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    fresh = await tasks.state(setup, acme.ada, sum_task)
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    starter = (await acme.fake.content.read_file(PLATFORM, sum_task, "task.yaml")).content
    broken = await save_task(
        setup, acme.ada, sum_task, {"task.yaml": Edit(b"name: Sum\n", head.tokens["task.yaml"])}
    )
    assert isinstance(broken, task_save.Draft)
    refused = await tasks.state(setup, acme.ada, sum_task)
    now = await acme.fake.content.list_files(PLATFORM, sum_task)
    await save_task(
        setup,
        acme.ada,
        sum_task,
        {
            "task.yaml": Edit(starter, now.tokens["task.yaml"]),
            "statement.md": Edit(b"Add two numbers.\n", now.tokens["statement.md"]),
        },
    )
    ready = await tasks.state(setup, acme.ada, sum_task)

    unwritten = tasks.Missing("statement", "The statement is not written yet.")
    assert fresh.missing == (unwritten,)
    firsts: dict[str, str] = {}
    for problem in refused.errors:
        firsts.setdefault(str(problem["path"][0]), problem["message"])
    assert firsts
    assert refused.missing == (
        unwritten,
        *(tasks.Missing(part, text) for part, text in firsts.items()),
    )
    assert ready.missing == ()


async def test_each_task_stands_with_the_marks_a_contestant_may_make_as_the_marking_allows(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    max_task = await make_task(setup, acme, "max")
    marked = STANDING.replace("    due: 2026-10-01T13:00:00Z\n", "    marks: 3\n") + (
        "leaderboards:\n"
        "  main:\n"
        "    title: Main\n"
        "    columns:\n"
        "      picked: {block: latest, from: {results: max}, where: {value: [max, marked]}}\n"
    )
    await write_contest(acme.fake, marked)
    observer = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)

    on_max, on_sum = await tasks.standing(setup, observer, SPRING)

    assert (on_max.task.id, on_max.marks) == (max_task, 1)
    assert on_sum.marks == 3
    await write_contest(acme.fake, STANDING)
    assert [line.marks for line in await tasks.standing(setup, observer, SPRING)] == [None, None]


STANDING = CONTEST_HEAD + (
    "tasks:\n"
    "  - id: max\n"
    "    release_at: 2026-10-01T11:00:00Z\n"
    "    closes: 2026-10-01T14:00:00Z\n"
    "  - id: sum\n"
    "    due: 2026-10-01T13:00:00Z\n"
)


async def test_the_contests_tasks_stand_in_its_order_with_drafts_and_timelines(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    max_task = await make_task(setup, acme, "max")
    await make_task(setup, acme, "extra")
    await publish(setup, acme, sum_task)
    first = await publish(setup, acme, max_task)
    head = await acme.fake.content.list_files(PLATFORM, max_task)
    broken = await save_task(
        setup, acme.ada, max_task, {"task.yaml": Edit(b"name: Max\n", head.tokens["task.yaml"])}
    )
    assert isinstance(broken, task_save.Draft)
    await write_contest(acme.fake, STANDING)
    observer = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)

    standing = await tasks.standing(setup, observer, SPRING)

    # The task the contest does not list is not on it.
    assert [(line.label, line.task) for line in standing] == [
        ("A", Named(max_task, "max")),
        ("B", Named(SUM, "sum")),
    ]
    on_max, on_sum = standing
    assert on_max.state.latest is not None and on_max.state.latest.number == first.number
    assert on_max.state.draft and on_max.state.errors
    assert on_max.timeline == tasks.Timeline(
        release_at=datetime(2026, 10, 1, 11, tzinfo=UTC),
        due=None,
        closes=datetime(2026, 10, 1, 14, tzinfo=UTC),
    )
    assert on_sum.state.latest is not None
    assert (on_sum.state.draft, on_sum.state.errors) == (False, ())
    assert on_sum.timeline == tasks.Timeline(
        release_at=datetime(2026, 10, 1, 10, tzinfo=UTC),
        due=datetime(2026, 10, 1, 13, tzinfo=UTC),
        closes=datetime(2026, 10, 1, 15, tzinfo=UTC),
    )
    # Someone holding a role at one task alone stands that one, and someone
    # holding none stands none.
    assert [
        line.task.name for line in await tasks.standing(setup, _held_at_task(acme), SPRING)
    ] == ["sum"]
    assert await tasks.standing(setup, _held_nowhere(acme), SPRING) == ()


async def test_settings_that_do_not_read_are_told_with_their_errors(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    observer = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.OBSERVER)
    await write_contest(acme.fake, "name: Spring\nstart: soon\n")

    with pytest.raises(InvalidDefinition) as invalid:
        await tasks.standing(setup, observer, SPRING)

    assert invalid.value.detail.startswith("There are 4 problems with the contest's settings.")
    assert {path_text(problem["path"]) for problem in invalid.value.errors} >= {"start"}
    with pytest.raises(NotFound):
        await tasks.standing(setup, observer, ContestId("acme/autumn"))


def _held_nowhere(acme: Acme) -> Organiser:
    return Organiser(
        user=User(id=9, username="eve"),
        grants=(),
        scope=Scope("acme", "spring"),
        role=Role.OBSERVER,
        identity=acme.ada.identity,
    )


def _held_at_task(acme: Acme) -> Organiser:
    scope = Scope("acme", "spring", "sum")
    return Organiser(
        user=User(id=9, username="eve"),
        grants=(RoleGrant(scope, Role.OBSERVER),),
        scope=scope,
        role=Role.OBSERVER,
        identity=acme.ada.identity,
    )

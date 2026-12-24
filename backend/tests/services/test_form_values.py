"""A contest's settings and a task's request read and saved as a form's
values, a save keeping the file's other settings and its checks.
"""

import pytest

from tests.services.conftest import ACME, SPRING, Acme, organiser, write_contest
from unicon.domain import settings_values
from unicon.domain.blocks.catalogue import Kind
from unicon.domain.definitions import DEFAULT_WAYS, Approval, Registration, Way
from unicon.domain.errors import AdminOnly, Conflict, Forbidden, Rejected
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.roles import Role, Scope
from unicon.domain.settings_values import MAX_FILE
from unicon.domain.submissions import Option
from unicon.domain.yaml_models import InvalidDefinition, load_yaml
from unicon.runtime.setup import Setup
from unicon.services import files, form_values
from unicon.services.access import Organiser
from unicon.services.formulas import StoredFormula
from unicon.services.publications import task_files
from unicon.services.tasks import save as task_save
from unicon.services.tasks.save import Draft, RequestEdit

COMMENTED = """\
# The contest's settings.
name: "Spring 2026"  # its name
start: 2026-10-03T12:00:00Z
end: 2026-10-03T17:00:00Z
state: draft
visibility: signed-in

# Teams.
contestants:
  most: 3  # at most three
tasks:
  - id: sum  # the first
leaderboards:
  main:  # everyone's
    title: Main
    columns:
      total: {block: count, over: {results: sum}}  # the score
"""


@pytest.fixture
async def manager(setup: Setup, acme: Acme, spring: ContestId) -> Organiser:
    await acme.fake.orgs.grant_role(8, Scope("acme", "spring"), Role.MANAGER)
    return await organiser(setup, acme.fake, 8, Scope("acme", "spring"), Role.MANAGER)


async def test_a_contests_settings_read_as_values_with_named_lists(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, COMMENTED)

    read = await form_values.read(setup, acme.ada, SPRING)

    assert read.unreadable is None
    assert read.token is not None
    assert read.values is not None
    assert read.values["contestants"] == {"most": 3}
    assert read.values["leaderboards"] == [
        {
            "key": "main",
            "title": "Main",
            "columns": [
                {"name": "total", "formula": {"block": "count", "over": {"results": "sum"}}}
            ],
        }
    ]


async def test_a_contests_leaderboard_formulas_read_back_with_their_text(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, COMMENTED)

    read = await form_values.read(setup, acme.ada, SPRING)

    assert read.formulas == {"main": {"total": "count(sum)"}}


async def test_a_tasks_stored_formulas_read_back_with_their_text(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await task_files.read(setup, acme.ada, sum_task)
    request = read.request
    request["scoring"]["values"] = {
        "half": {"block": "div", "of": [1, 2]},
        "total": {"block": "add", "of": [{"value": "half"}, 1]},
        "medal": {"text": "gold"},
    }

    await task_save.save(
        setup, acme.ada, sum_task, {}, request=RequestEdit(request, read.token), keep_as_draft=True
    )

    after = await task_files.read(setup, acme.ada, sum_task)
    assert after.formulas == {
        "half": StoredFormula("1 / 2", Kind.NUMBER),
        "total": StoredFormula("half + 1", Kind.NUMBER),
        "medal": StoredFormula('"gold"', Kind.TEXT),
    }


async def test_the_settings_offer_the_orgs_machines_once_it_has_one(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, COMMENTED)
    ours = Option("ours", "Our machines (Unicon)")

    assert (await form_values.read(setup, acme.ada, SPRING)).machines == (ours,)

    acme.fake.ci.machine(ACME, [])
    assert (await form_values.read(setup, acme.ada, SPRING)).machines == (
        ours,
        Option("theirs", "Your org's machines"),
        Option("any", "Any"),
    )


async def test_a_contest_on_its_orgs_machines_saves_with_a_note_while_it_has_none(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    """The choice stays offered once made, and the save only warns."""
    await write_contest(acme.fake, COMMENTED.replace("visibility", "machines: theirs\nvisibility"))
    read = await form_values.read(setup, acme.ada, SPRING)
    assert ([each.id for each in read.machines], read.pool) == (["ours", "theirs"], "theirs")

    async def save(content: str) -> tuple[str, ...]:
        current = await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")
        written = await files.write(
            setup, acme.ada, SPRING, "contest.yaml", content.encode(), current.token
        )
        assert isinstance(written, files.Written)
        return written.notes

    assert await save(COMMENTED.replace("visibility", "machines: theirs\nvisibility")) == (
        "The contest grades on the org's machines and the org has none yet, so its gradings "
        "are refused when they start until one is added under Machines.",
    )
    assert await save(COMMENTED.replace("visibility", "machines: any\nvisibility")) == (
        "The org has no machine yet, so the contest's gradings run on Unicon's machines.",
    )
    assert await save(COMMENTED) == ()


async def test_settings_that_do_not_read_say_why(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, "name: [unclosed\n")

    read = await form_values.read(setup, acme.ada, SPRING)

    assert read.values is None
    assert read.unreadable
    assert read.token is not None


async def test_saving_values_changes_only_what_the_form_changed(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, COMMENTED)
    read = await form_values.read(setup, acme.ada, SPRING)
    assert read.values is not None
    values = read.values
    values["contestants"]["most"] = 4
    values["leaderboards"][0]["columns"][0]["name"] = "points"

    await form_values.write_contest(setup, acme.ada, SPRING, values, read.token)

    after = await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")
    changed = COMMENTED.replace("most: 3", "most: 4").replace("total:", "points:")
    assert load_yaml(after.content) == load_yaml(changed)


async def test_a_stale_token_is_refused_with_nothing_written(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await form_values.read(setup, acme.ada, SPRING)
    assert read.values is not None
    await write_contest(acme.fake, COMMENTED)
    acme.fake.reset_calls()

    with pytest.raises(Conflict):
        await form_values.write_contest(setup, acme.ada, SPRING, read.values, read.token)

    assert acme.fake.calls_to("write_file") == []


async def test_a_manager_may_not_change_an_admin_only_key_by_values(
    setup: Setup, acme: Acme, sum_task: TaskId, manager: Organiser
) -> None:
    read = await form_values.read(setup, manager, SPRING)
    assert read.values is not None
    values = {**read.values, "state": "published"}
    acme.fake.reset_calls()

    with pytest.raises(AdminOnly):
        await form_values.write_contest(setup, manager, SPRING, values, read.token)

    assert acme.fake.calls_to("write_file") == []


async def test_an_observer_reads_and_may_not_save(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    acme.fake.add_user(9, "carol")
    await acme.fake.orgs.grant_role(9, Scope("acme", "spring"), Role.OBSERVER)
    observer = await organiser(setup, acme.fake, 9, Scope("acme", "spring"), Role.OBSERVER)

    read = await form_values.read(setup, observer, SPRING)
    assert read.values is not None

    with pytest.raises(Forbidden):
        await form_values.write_contest(setup, observer, SPRING, read.values, read.token)


@pytest.mark.parametrize(
    ("change", "path"),
    [
        (
            lambda leaderboards: leaderboards.append({"key": "main", "title": "Again"}),
            ("leaderboards", "main"),
        ),
        (
            lambda leaderboards: leaderboards[0]["columns"].append({"name": "total", "formula": 1}),
            ("leaderboards", "main", "columns", "total"),
        ),
    ],
)
async def test_two_entries_with_one_name_are_refused_at_that_name(
    setup: Setup, acme: Acme, sum_task: TaskId, change: object, path: tuple[str, ...]
) -> None:
    await write_contest(acme.fake, COMMENTED)
    read = await form_values.read(setup, acme.ada, SPRING)
    assert read.values is not None
    assert callable(change)
    change(read.values["leaderboards"])

    with pytest.raises(InvalidDefinition) as refused:
        await form_values.write_contest(setup, acme.ada, SPRING, read.values, read.token)

    assert [problem["path"] for problem in refused.value.errors] == [path]


@pytest.mark.parametrize(
    ("column", "path"),
    [
        ({"name": "", "formula": 1}, ("leaderboards", "main", "columns", "")),
        ({"name": "rest"}, ("leaderboards", "main", "columns", "rest")),
    ],
)
async def test_a_column_with_no_name_or_no_formula_is_refused_at_its_path(
    setup: Setup, acme: Acme, sum_task: TaskId, column: dict[str, object], path: tuple[str, ...]
) -> None:
    await write_contest(acme.fake, COMMENTED)
    read = await form_values.read(setup, acme.ada, SPRING)
    assert read.values is not None
    read.values["leaderboards"][0]["columns"].append(column)

    with pytest.raises(InvalidDefinition) as refused:
        await form_values.write_contest(setup, acme.ada, SPRING, read.values, read.token)

    assert [problem["path"][: len(path)] for problem in refused.value.errors] == [path]


async def test_a_freeze_with_no_end_is_refused_at_the_freeze(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await form_values.read(setup, acme.ada, SPRING)
    assert read.values is not None
    read.values["freeze"] = {"from": "2026-10-03T16:00:00Z"}

    with pytest.raises(InvalidDefinition) as refused:
        await form_values.write_contest(setup, acme.ada, SPRING, read.values, read.token)

    assert [problem["path"] for problem in refused.value.errors] == [("freeze", "until")]


async def test_a_tasks_request_saved_reads_back_as_saved(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await task_files.read(setup, acme.ada, sum_task)
    request = read.request
    request["name"] = "Sum of Three"
    request["scoring"]["groups"] = {"first": {"input": ["1.in"]}}

    await task_save.save(setup, acme.ada, sum_task, {}, request=RequestEdit(request, read.token))

    after = await task_files.read(setup, acme.ada, sum_task)
    assert after.request == request
    assert after.token != read.token


async def test_a_task_value_holding_dollar_braces_is_refused_before_any_write(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await task_files.read(setup, acme.ada, sum_task)
    read.request["name"] = "Sum ${{ secrets.x }}"

    with pytest.raises(InvalidDefinition) as refused:
        await task_save.save(
            setup, acme.ada, sum_task, {}, request=RequestEdit(read.request, read.token)
        )

    assert refused.value.errors == [
        {"path": ("name",), "message": "A value can't hold ${{, which Forgejo reads as code."}
    ]
    assert (await task_files.read(setup, acme.ada, sum_task)).token == read.token


async def test_a_task_part_of_the_wrong_shape_is_refused_even_as_a_draft(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await task_files.read(setup, acme.ada, sum_task)
    read.request["environment"] = "python"
    read.request["inputs"]["code"] = {"contestant": {"options": "python"}}
    del read.request["scoring"]

    with pytest.raises(InvalidDefinition) as refused:
        await task_save.save(
            setup,
            acme.ada,
            sum_task,
            {},
            request=RequestEdit(read.request, read.token),
            keep_as_draft=True,
        )

    assert refused.value.errors == [
        {
            "path": ("environment",),
            "message": "This must be a set of named settings, not a single value.",
        },
        {"path": ("inputs", "code", "contestant", "options"), "message": "This must be a list."},
    ]
    assert (await task_files.read(setup, acme.ada, sum_task)).token == read.token


async def test_a_task_group_that_picks_nothing_is_a_draft_naming_the_group(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    read = await task_files.read(setup, acme.ada, sum_task)
    read.request["scoring"]["groups"] = {"first": {}}

    saved = await task_save.save(
        setup, acme.ada, sum_task, {}, request=RequestEdit(read.request, read.token)
    )

    assert isinstance(saved, Draft)
    assert [error["path"] for error in saved.errors] == [("scoring", "groups", "first")]


async def test_settings_values_over_the_most_a_file_holds_are_refused_before_any_write(
    setup: Setup, acme: Acme, monkeypatch: pytest.MonkeyPatch
) -> None:
    contest = await form_values.read(setup, acme.ada, SPRING)
    big = {"name": "x" * MAX_FILE}

    def unwritten(*_: object) -> str:
        raise AssertionError("values over the limit were written")

    monkeypatch.setattr(settings_values, "dump_yaml", unwritten)
    acme.fake.reset_calls()

    with pytest.raises(Rejected, match="Settings can be at most 256 KB"):
        await form_values.write_contest(setup, acme.ada, SPRING, big, contest.token)

    assert acme.fake.calls_to("write_file") == []


async def test_the_settings_say_what_a_way_in_takes_where_the_file_says_nothing(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, COMMENTED)

    told = (await form_values.read(setup, acme.ada, SPRING)).defaults

    # Read back, the ways a contest names none of are the model's own.
    assert Registration.model_validate({"ways": list(told.ways)}).ways == DEFAULT_WAYS
    assert told.approval == {
        "invite": Way.model_validate({"invite": {}}).approval,
        "signup": Way.model_validate({"signup": {}}).approval,
    }
    assert told.approval == {"invite": Approval.AUTO, "signup": Approval.MANUAL}

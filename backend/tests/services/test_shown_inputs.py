"""The inputs `show` shows, and the organisers' preview of a draft `show`: the
task's page lists the runs whose inputs are shown at a moment that has come,
each file served through the download door, and anything not shown not found.
"""

import contextlib
from datetime import UTC, datetime

import pytest

from tests.services.conftest import SPRING, Acme, make_task, released, signed_in
from tests.services.test_marks import _observer_of
from tests.services.test_publication_checks import (
    AFTER_CLOSE,
    BEFORE_CLOSE,
    _checked,
    _rows,
    _submit,
)
from tests.services.test_read_artifacts import R3, _batch, _built, _report, _save, _step
from tests.services.test_run_task_saves import TASKS, _workflow_files
from tests.test_run_task import ISLANDS_AFTER, ISLANDS_ALWAYS, built_in
from unicon.domain.errors import Forbidden, NotFound
from unicon.domain.grading import GradingStatus
from unicon.domain.identity import PLATFORM
from unicon.domain.roles import Scope
from unicon.domain.types import Type
from unicon.domain.yaml_models import InvalidDefinition, path_text
from unicon.runtime.setup import Setup
from unicon.services import contest_home, landing, release, submissions
from unicon.services.publications import contestant_view
from unicon.services.results import releases
from unicon.testing import FakeClock

SHOWN = TASKS["islands"][0].replace(
    ISLANDS_ALWAYS,
    ISLANDS_ALWAYS + "      inputs: [time_limit]\n",
)
"""islands showing its time limit, and its samples' input and answer, as
soon as a grading ends."""
ST2 = TASKS["islands"][0].replace(
    ISLANDS_ALWAYS,
    "    always:\n      runs: [{of: st2_tests, fields: [input, verdict]}]\n",
)
"""islands showing, of each submission, the input and verdict of the runs
of st2_tests, and nothing else as soon as a grading ends."""

BEFORE_START = datetime(2026, 9, 26, 9, 55, tzinfo=UTC)
BY_MOMENT = TASKS["islands"][0].replace(
    ISLANDS_AFTER,
    "    after_deadline:\n      runs: [{of: st1_tests, fields: [input]}]\n"
    "    after_release:\n      runs: [{of: st2_tests, fields: [input]}]\n",
)
"""islands showing the inputs of one group of runs at each moment."""


async def test_the_task_page_lists_the_runs_and_settings_shown_now_and_serves_their_files(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, SHOWN)
    session = await _submit(setup, acme, islands)

    page = await contest_home.task(setup, await release.seen_task(setup, session, islands.task))

    assert page.shown_inputs == {"time_limit": 2}
    assert [(run["group"], run["place"]) for run in page.runs] == [
        ("sample_tests", 1),
        ("sample_tests", 2),
    ]
    assert page.runs[0]["key"] == {
        "input": {"file": "samples/1.in"},
        "answer": {"file": "samples/1.ans"},
    }
    found = await contest_home.shown_input(setup, session, islands.task, "input", "sample_tests", 2)
    assert found.door is not None and found.files == ()
    # Saved under its own name, which the run's key above already shows.
    assert found.name == "2.in"
    # A run whose input is not shown, a setting given inline, and one not
    # shown at all are each not found, telling nothing of what is hidden.
    for name, group, place in (
        ("input", "all", 3),
        ("input", "sample_tests", 3),
        ("time_limit", None, None),
        ("memory_limit", None, None),
    ):
        with pytest.raises(NotFound):
            await contest_home.shown_input(setup, session, islands.task, name, group, place)


async def test_a_visitor_fetches_a_shown_input_and_a_hidden_one_is_as_one_not_there(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, SHOWN)

    found = await landing.shown_input(setup, islands.task, "input", "sample_tests", 1)

    assert found.door is not None and found.files == ()
    with pytest.raises(NotFound) as hidden:
        await landing.shown_input(setup, islands.task, "input", "all", 3)
    for name, group, place in (("nothing", None, None), ("input", "nowhere", 1)):
        with pytest.raises(NotFound) as missing:
            await landing.shown_input(setup, islands.task, name, group, place)
        assert str(missing.value) == str(hidden.value)


async def test_an_input_is_fetched_only_once_its_moment_has_come(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, BY_MOMENT)
    acme.fake.add_user(31, "dee")
    session = await signed_in(setup, acme.fake, 31)

    async def shown() -> list[str]:
        """The groups whose first run's input is fetched now, the same by
        one signed in as by a visitor."""
        mine, visitors = [], []
        for group in ("sample_tests", "st1_tests", "st2_tests"):
            asked = islands.task, "input", group, 1
            with contextlib.suppress(NotFound):
                await contest_home.shown_input(setup, session, *asked)
                mine.append(group)
            with contextlib.suppress(NotFound):
                await landing.shown_input(setup, *asked)
                visitors.append(group)
        assert mine == visitors
        return mine

    clock.set(BEFORE_START)
    assert await shown() == []
    clock.set(BEFORE_CLOSE)
    assert await shown() == ["sample_tests"]
    clock.set(AFTER_CLOSE)
    assert await shown() == ["sample_tests", "st1_tests"]
    await releases.release(setup, acme.ada, islands.task, confirmed=True)
    assert await shown() == ["sample_tests", "st1_tests", "st2_tests"]
    await releases.hide_again(setup, acme.ada, islands.task, confirmed=True)
    assert await shown() == ["sample_tests", "st1_tests"]


async def test_a_listing_of_a_shown_file_opens_no_door(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, SHOWN)
    acme.fake.reset_calls()

    found = await landing.shown_input(setup, islands.task, "input", "sample_tests", 1, listing=True)

    assert (found.door, found.name, found.files) == (None, "1.in", ())
    assert acme.fake.calls_to("media_door") == []


async def test_a_shown_folder_serves_the_files_it_holds_and_no_other_path(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)
    async with setup.unit_of_work() as ctx:
        published = await contestant_view.task(
            ctx, islands.task, await contestant_view.contest(ctx, SPRING)
        )
        assert published is not None
        folder = (Type.FOLDER, "samples")

        listed = await contestant_view.shown_input(ctx, published, folder, None)
        one = await contestant_view.shown_input(ctx, published, folder, "1.in")
        for path in ("9.in", "../tests/3.in", "samples/1.in"):
            with pytest.raises(NotFound, match=r"There is no such file\."):
                await contestant_view.shown_input(ctx, published, folder, path)

    assert listed.files == ("1.ans", "1.in", "2.ans", "2.in") and listed.door is None
    assert listed.name is None
    assert one.door is not None and one.name == "1.in"


async def test_the_owner_fetches_the_input_of_a_run_their_submission_shows(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme, ST2)
    session = await _submit(setup, acme, islands)
    [early] = await _rows(setup, "grading")
    await _step(setup, acme, early.id, "grading", "solution", _batch({R3: "time_limit"}))
    await _step(setup, acme, early.id, "grading", "compare", _batch(score=True))
    await _report(setup, early.id, "grading")
    await setup.settle()

    [mine] = await submissions.mine(setup, await released(setup, session, islands.task))
    assert mine.grading is not None
    assert [(run["group"], run["place"], run["outcomes"]) for run in mine.grading.runs] == [
        ("st2_tests", 1, []),
        ("st2_tests", 2, [{"title": "verdict", "word": "accepted", "colour": "green"}]),
    ]
    found = await submissions.shown_input(
        setup, await released(setup, session, islands.task), 1, "st2_tests", 1, "input"
    )
    assert found.door is not None
    for group, place, name in (
        ("st2_tests", 1, "answer"),
        ("st2_tests", 3, "input"),
        ("all", 3, "input"),
    ):
        with pytest.raises(NotFound):
            await submissions.shown_input(
                setup, await released(setup, session, islands.task), 1, group, place, name
            )


async def test_the_preview_answers_the_contestants_page_of_a_made_up_submission_at_a_moment(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)
    draft = {
        "always": {"values": ["sample_score"]},
        "after_deadline": {"values": ["st1"]},
        "after_release": {
            "values": ["st2"],
            "runs": [{"of": "st2_tests", "fields": ["input", "score"]}],
        },
    }

    before = await submissions.preview(setup, acme.ada, islands.task, draft, "always")
    released = await submissions.preview(setup, acme.ada, islands.task, draft, "after_release")

    # Each moment is read alone: a release shows st2 and its runs, not
    # what the deadline shows.
    assert [value.name for value in before.result.run_values] == ["sample_score"]
    assert all(value.number is not None for value in before.result.run_values)
    assert (before.result.runs, before.hidden) == ((), len(before.sample))
    assert [value.name for value in released.result.run_values] == ["sample_score", "st2"]
    assert [(run["group"], run["place"]) for run in released.result.runs] == [
        ("st2_tests", 1),
        ("st2_tests", 2),
    ]
    assert released.hidden == len(released.sample) - 2
    # Each outcome reads as its first word, the same in every answer.
    accepted = {"word": "accepted", "colour": "green"}
    assert [row["verdict"] for row in before.sample[:2]] == [accepted, accepted]
    assert before.sample == released.sample


async def test_the_preview_is_refused_to_one_who_does_not_observe_the_task(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)
    elsewhere = _observer_of(acme, Scope("acme", "spring", "sum"))

    with pytest.raises(Forbidden):
        await submissions.preview(setup, elsewhere, islands.task, {}, "always")


async def test_the_preview_checks_the_draft_alone(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    islands = await _checked(setup, acme)

    with pytest.raises(InvalidDefinition) as refused:
        await submissions.preview(
            setup,
            acme.ada,
            islands.task,
            {
                "always": {"values": ["nothing"], "outputs": ["time_ms"]},
                "after_deadline": {"values": ["st1"]},
                "after_release": {"values": ["total"]},
            },
            "always",
        )
    assert [path_text(problem["path"]) for problem in refused.value.errors] == [
        "scoring.show.always.values[0]",
        "scoring.show.always.outputs[0]",
        "scoring.show.after_release.values[0]",
    ]
    with pytest.raises(InvalidDefinition):
        await submissions.preview(setup, acme.ada, islands.task, {"now": ["total"]}, "always")
    with pytest.raises(InvalidDefinition):
        await submissions.preview(setup, acme.ada, islands.task, {}, "now")


GAME = """\
name: Guess
workflow: unicon/game@v1
inputs:
  code: {contestant: {label: Your solution, max_size: 1MB}}
  language: {contestant: {options: [python, cpp], default: python}}
  judge: judge/
  judge_language: python
  judge_manifest: judge/program.yaml
  time_limit: 1
  memory_limit: 256
  judge_time_limit: 3
  judge_memory_limit: 256
runs:
  - {input: tests/1.in}
  - {input: tests/2.in}
scoring:
  values:
    slowest: {block: max, over: {runs: all}, of: {run: [all, time_ms]}}
  show:
    always:
      values: [slowest]
"""
"""A task over `unicon/interactive@v4`, whose `log` is its step's
`contestant.log`, given once for the batch."""


async def test_the_preview_takes_an_output_given_once_under_its_ports_name(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(BEFORE_CLOSE)
    task = await make_task(setup, acme, "guess")
    workflow = await acme.fake.workflows.create_workflow(
        PLATFORM, "unicon", "game", _workflow_files(built_in("unicon/interactive@v4")[1])
    )
    await acme.fake.workflows.create_workflow_version(PLATFORM, workflow, "v1")
    await _save(
        setup,
        acme,
        task,
        {
            "task.yaml": GAME.encode(),
            "statement.md": b"Guess the number.\n",
            "judge/judge.py": b"print('judged')\n",
            "judge/program.yaml": b"values:\n  guesses: {better: lower, at_least: 0}\n",
            "tests/1.in": b"1\n",
            "tests/2.in": b"2\n",
        },
    )

    # Nothing is published yet: the preview reads the saved draft.
    assert (await submissions.preview(setup, acme.ada, task, {}, "always")).result.runs == ()
    [save] = await _rows(setup, "save")
    for step in ("build-contestant+judge-judge", "build-decide"):
        await _step(setup, acme, save.id, "save", step, _built())
    assert await _report(setup, save.id, "save") is GradingStatus.DONE
    await setup.settle()

    await submissions.preview(setup, acme.ada, task, {"always": {"outputs": ["log"]}}, "always")
    with pytest.raises(InvalidDefinition) as refused:
        await submissions.preview(
            setup,
            acme.ada,
            task,
            {"always": {"runs": [{"of": "all", "fields": ["log"]}]}},
            "always",
        )
    assert [path_text(problem["path"]) for problem in refused.value.errors] == [
        "scoring.show.always.runs[0].fields[0]"
    ]

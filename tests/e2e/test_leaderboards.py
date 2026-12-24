"""Rank one contest on a leaderboard that reads a value hidden until the
close, on the running compose stack.

The contest's leaderboard reads `total`, shown after the deadline, which is
the task's close. Before the close a contestant sees a dash there, not the
points so far, and organisers see the number. After the close the contestant sees it
too.
"""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e import api
from tests.e2e.stack import (
    APP,
    CREATE_TIMEOUT_MS,
    SAMPLE,
    STATEMENT,
    VERDICT_TIMEOUT_MS,
    approve,
    contest_settings,
    create,
    create_account,
    create_org,
    local,
    needs_stack,
    open_contest,
    open_page,
    register,
    reload_page,
    save_task,
    save_until,
    sign_in,
    status_of,
    submission_rate,
    submit,
    task_timeline,
    upload_run_file,
    write_statement,
)

pytestmark = [needs_stack]


def until_shown(
    page: Page, find: Callable[[], Locator], text: str | re.Pattern[str]
) -> None:
    """Read `find` again, reloading the page, until it shows `text`."""
    deadline = time.monotonic() + VERDICT_TIMEOUT_MS / 1000
    while True:
        try:
            expect(find()).to_contain_text(text, timeout=10_000)
            return
        except AssertionError:
            if time.monotonic() > deadline:
                raise
            reload_page(page)


def cell(page: Page, table: str, who: str, index: int) -> Callable[[], Locator]:
    """The `index`th data cell of `who`'s row on `table`, after the place and
    the contestant."""
    row = (
        page.get_by_role("table", name=table, exact=True)
        .get_by_role("row")
        .filter(has=page.get_by_role("cell", name=re.compile(re.escape(who), re.I)))
    )
    return lambda: row.get_by_role("cell").nth(index + 2)


def formula(page: Page, box: Locator, text: str) -> None:
    """Replace the formula with `text`. A new column already says `1`.
    ControlOrMeta selects that on the runner and on a Mac, where Meta
    alone does not, so the typed line replaces it instead of sticking
    on the end. Escape then closes the completion menu.
    """
    box.click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.insert_text(text)
    page.keyboard.press("Escape")


def add_value(page: Page, scoring: Locator, text: str, name: str, when: str) -> None:
    scoring.get_by_role("button", name="Add a value").click()
    line = scoring.get_by_role("textbox", name=re.compile(r"^value_\d+$")).last
    formula(page, line, text)
    named = scoring.get_by_role("textbox", name="Name").last
    named.fill(name)
    named.press("Tab")
    shown(scoring, name, when)


def moment(scoring: Locator, part: str, when: str) -> Locator:
    """The box for `part` at the moment `when` in the grid of what contestants
    see: a value by its name, a run's field as `score of <group>`."""
    return scoring.get_by_role("table", name="What contestants see").get_by_role(
        "checkbox", name=f"{part}, {when}", exact=True
    )


def shown(scoring: Locator, name: str, when: str) -> None:
    moment(scoring, name, when).check()


def add_group(
    page: Page, scoring: Locator, name: str, rows: list[str], when: str
) -> None:
    """A group of `rows`, and its runs' score shown at `when`: the runs
    added in the grid start as all's, which is picked off for the group."""
    scoring.get_by_role("button", name="Add a group").click()
    box = scoring.locator("input[aria-label^='Name of group_']").last
    box.fill(name)
    page.keyboard.press("Tab")
    for row in rows:
        scoring.get_by_role("checkbox", name=f"{row} in {name}").check()
    scoring.get_by_role("button", name="Add runs").click()
    scoring.get_by_role("rowgroup", name="Runs: all, every run").get_by_role(
        "combobox", name="Runs of"
    ).select_option(label=name)
    moment(scoring, f"score of {name}", when).check()


def score_a_hidden_final(organiser: Page) -> None:
    """Add a second run whose verdict, and the total it counts in, contestants
    see only after the deadline."""
    runs = organiser.get_by_role("region", name="Runs")
    runs.get_by_role("button", name="Add a row").click()
    upload_run_file(organiser, 2, "input", "final.in", b"5 7\n")
    upload_run_file(organiser, 2, "answer", "final.ans", b"12\n")

    scoring = organiser.get_by_role("region", name="Scoring")
    # SUM shows every run's verdict and score always, Final's among them.
    scoring.get_by_role("button", name="Remove the runs of all").click()
    # A run is named by its test's files, each by its path: a file the page
    # takes goes in a folder of its own, under its row and input.
    add_group(organiser, scoring, "main_tests", ["1.in, 1.ans"], "Always")
    add_group(
        organiser,
        scoring,
        "final_tests",
        ["runs/2/input/final.in, runs/2/answer/final.ans"],
        "After the deadline",
    )
    add_value(organiser, scoring, "50 * sum(main_tests.score)", "main_points", "Always")
    add_value(
        organiser,
        scoring,
        "50 * sum(final_tests.score)",
        "final_points",
        "After the deadline",
    )
    add_value(
        organiser, scoring, "main_points + final_points", "total", "After the deadline"
    )
    moment(scoring, "score", "Always").uncheck()


def add_total_leaderboard(organiser: Page, org: str) -> None:
    """A public leaderboard, `IOI`, of each contestant's latest total."""
    open_page(organiser, f"{APP}/orgs/{org}/contests/spring/leaderboards")
    organiser.get_by_role("button", name="Add a leaderboard").click()
    organiser.get_by_role(
        "region", name="Leaderboard leaderboard", exact=True
    ).get_by_role("textbox", name="Name", exact=True).first.fill("IOI")
    leaderboard = organiser.get_by_role("region", name="Leaderboard ioi", exact=True)
    leaderboard.get_by_role("radio", name="Anyone").check()
    formula(
        organiser,
        leaderboard.get_by_role("group", name="points").get_by_role(
            "textbox", name="points"
        ),
        "latest(sum).total",
    )
    save_until(
        organiser,
        organiser.get_by_role("button", name="Save", exact=True),
        organiser.get_by_text("Saved.", exact=True),
    )


def test_a_hidden_total_is_a_dash_until_the_close_and_organisers_see_it(
    browser: Browser,
) -> None:
    stamp = secrets.token_hex(3)
    organiser_name, contestant_name = f"e2e-o-{stamp}", f"e2e-c-{stamp}"
    org = f"e2e-org-{stamp}"
    organiser_password = create_account(organiser_name)
    contestant_password = create_account(contestant_name)

    organiser = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    contestant = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    for page in (organiser, contestant):
        page.set_default_timeout(30_000)

    sign_in(organiser, organiser_name, organiser_password)
    create_org(organiser, org)
    create(organiser, "spring", "Create contest", "New contest")
    workflow = api.publish_classic(api.Caller.of(organiser), org)
    create(organiser, "sum", "Create task", "New task", workflow)
    api.save_task(
        api.Caller.of(organiser),
        f"/orgs/{org}/contests/spring/tasks/sum",
        f"name: sum\nworkflow: {workflow}\n{api.SUM}",
        api.SUM_FILES,
    )
    reload_page(organiser)
    task_page = organiser.url

    score_a_hidden_final(organiser)
    submission_rate(organiser, 10, 60)
    save_task(organiser)
    write_statement(organiser, task_page, STATEMENT)

    add_total_leaderboard(organiser, org)
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    contest_settings(
        organiser,
        org,
        "spring",
        Name=f"Spring {stamp}",
        Start=local(now - timedelta(hours=1)),
        End=local(now + timedelta(days=2)),
        seen="Anyone, signed in or not",
    )
    task_timeline(organiser, org, "spring", "A · sum", closes=now + timedelta(hours=2))
    open_contest(organiser, org, "spring")

    sign_in(contestant, contestant_name, contestant_password)
    register(contestant, org, "spring")
    approve(organiser, org, "spring", contestant_name)
    expect(contestant.get_by_text("You are in")).to_be_visible(
        timeout=CREATE_TIMEOUT_MS
    )
    open_page(contestant, f"{APP}/contests/{org}/spring/tasks/sum")
    submit(contestant, 1, SAMPLE)
    assert status_of(contestant, 1) == "GRADED"

    public = f"{APP}/contests/{org}/spring/leaderboards"
    open_page(contestant, public)
    until_shown(contestant, cell(contestant, "IOI", contestant_name, 0), "\u2013")
    open_page(organiser, public)
    until_shown(organiser, cell(organiser, "IOI", contestant_name, 0), "100")

    last = datetime.now(UTC)
    reveal = last.replace(second=0, microsecond=0) + timedelta(minutes=1)
    time.sleep(max(0.0, (reveal - datetime.now(UTC)).total_seconds()) + 1)
    task_timeline(organiser, org, "spring", "A · sum", closes=reveal)
    open_page(contestant, public)
    until_shown(contestant, cell(contestant, "IOI", contestant_name, 0), "100")

"""The events hook on the running compose stack: bootstrap run again keeps
one, the backend takes events at the path the hook calls, and an organiser's
reply to a question reaches the asker's open page through it.

Forgejo sends a question's events only through the hook, so a reply the
asker hears of is a reply the hook delivered.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import uuid
from urllib.parse import urlsplit

from playwright.sync_api import Browser

from bootstrap import events_hook
from bootstrap.compose import Compose
from bootstrap.forgejo import Forgejo
from tests.e2e import api
from tests.e2e.stack import (
    APP,
    COMPOSE,
    CREATE_TIMEOUT_MS,
    DEPLOY,
    create_account,
    needs_stack,
    open_page,
    sign_in,
)

pytestmark = [needs_stack]


def _files() -> list[str]:
    """The compose files the e2e command names, as bootstrap takes them."""
    return [COMPOSE[index + 1] for index, word in enumerate(COMPOSE) if word == "-f"]


def test_a_second_bootstrap_leaves_forgejo_with_one_system_hook() -> None:
    files = _files()
    arguments = [part for file in files for part in ("-f", file)]

    run = subprocess.run(
        [sys.executable, "-m", "bootstrap", *arguments],
        cwd=DEPLOY,
        capture_output=True,
        text=True,
        check=False,
    )

    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-3000:]
    assert "  present  forgejo events hook" in run.stdout.splitlines()
    compose = Compose(DEPLOY, files)
    token = compose.settings()["UNICON_FORGEJO_ADMIN_TOKEN"]
    forgejo = Forgejo(compose, "forgejo")
    status, hooks = forgejo.api("GET", events_hook.HOOKS_PATH, token=token)
    assert status == 200
    # Forgejo 17 lists system hooks here, never default ones, expands
    # `issues` into the issue events it stands for, and keeps only the
    # events it knows.
    assert [hook["config"]["url"] for hook in hooks] == [events_hook.EVENTS_URL]
    assert set(events_hook.EVENTS) <= set(hooks[0]["events"])


READ_DOCUMENT = (
    "import sys, urllib.request; "
    "sys.stdout.write(urllib.request.urlopen("
    "'http://localhost:8000/openapi.json').read().decode())"
)
"""The proxy answers 404 for the backend's OpenAPI document, so it is read
inside the backend's own container, from the backend the hook calls."""


def test_the_backend_takes_events_where_the_hook_sends_them() -> None:
    shown = Compose(DEPLOY, _files()).execute("backend", "python", "-c", READ_DOCUMENT)

    paths = [
        path
        for path, operations in json.loads(shown)["paths"].items()
        if operations.get("post", {}).get("operationId") == "receiveForgejoEvent"
    ]

    assert paths == [urlsplit(events_hook.EVENTS_URL).path]


LISTEN = """() => {
  window.heard = [];
  const source = new EventSource('/api/v1/live');
  source.addEventListener('question', (event) => window.heard.push(event.data));
  return new Promise((resolve) => source.addEventListener('open', resolve));
}"""


def test_a_reply_to_a_question_reaches_the_askers_page(browser: Browser) -> None:
    suffix = secrets.token_hex(3)
    org = f"hook{suffix}"
    organiser = api.Caller(browser, f"hookorg{suffix}")
    asker_name = f"hookask{suffix}"
    page = browser.new_context().new_page()
    sign_in(page, asker_name, create_account(asker_name))
    asker = api.Caller.of(page)

    organiser.send("POST", "/orgs", {"name": org})
    contest = f"/orgs/{org}/contests/qa"
    organiser.send("POST", f"/orgs/{org}/contests", {"name": "qa"})
    organiser.send("POST", f"{contest}/tasks", {"name": "sum"})
    api.write_contest(organiser, contest, api.contest_yaml("QA", "sum", "draft"))
    workflow = api.publish_classic(organiser, org)
    api.save_task(
        organiser,
        f"{contest}/tasks/sum",
        f"name: sum\nworkflow: {workflow}\n{api.SUM}",
        {"statement.md": "# Sum\n\nAdd two numbers.\n", **api.SUM_FILES},
    )
    api.open_once_published(
        organiser, contest, api.contest_yaml("QA", "sum", "published")
    )
    api.let_in(organiser, asker, contest)
    open_page(page, f"{APP}/")
    page.evaluate(LISTEN)

    question = asker.send(
        "POST",
        f"{contest}/questions",
        {
            "title": "Input",
            "body": "One line?",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    # The question's own events may be heard first; the reply is what counts.
    page.wait_for_timeout(5_000)
    before = page.evaluate("window.heard.length")
    organiser.send(
        "POST",
        f"{contest}/organise/questions/{question['asker']}/{question['number']}/replies",
        {"body": "Yes, one line.", "idempotency_key": uuid.uuid4().hex},
    )

    page.wait_for_function(f"window.heard.length > {before}", timeout=CREATE_TIMEOUT_MS)
    replies = asker.get(f"{contest}/questions")
    assert [message["body"] for message in replies[0]["messages"]][-1] == (
        "Yes, one line."
    )

"""The events hook, which sends every repository's issue events and the end
of every pipeline to the backend: bootstrap makes it as a system hook, and
makes it again whenever the fingerprint .env keeps is not the one of the
secret in .env and the events the hook is for.
"""

from __future__ import annotations

import pytest

from bootstrap import events_hook, main
from bootstrap.summary import Summary
from tests.forgejo_fake import FakeForgejo

TOKEN = "provisioning-token"


def _values(secret: str, made_for: str | None = None) -> dict[str, str]:
    values = {"UNICON_FORGEJO_ADMIN_TOKEN": TOKEN, "UNICON_EVENT_SECRET": secret}
    if made_for is not None:
        values["UNICON_EVENT_HOOK_FOR"] = made_for
    return values


def test_a_site_set_up_before_the_hook_sent_the_ends_of_pipelines_gets_a_new_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeForgejo()
    values = _values("s3cret")
    with monkeypatch.context() as before:
        before.setattr(events_hook, "EVENTS", ["issues", "issue_comment"])
        main.make_events_hook(fake, values, Summary())

    main.make_events_hook(fake, values, Summary())
    main.make_events_hook(fake, values, Summary())

    assert fake.writes() == [
        ("POST", "/admin/hooks"),
        ("DELETE", "/admin/hooks/1"),
        ("POST", "/admin/hooks"),
    ]
    assert [hook["events"] for hook in fake.hooks] == [events_hook.EVENTS]


def test_the_hook_is_made_once_as_a_system_hook() -> None:
    fake = FakeForgejo()
    values = _values("s3cret")

    main.make_events_hook(fake, values, Summary())
    made_for = values["UNICON_EVENT_HOOK_FOR"]
    main.make_events_hook(fake, values, Summary())

    assert made_for == events_hook.fingerprint("s3cret")
    assert fake.writes() == [("POST", "/admin/hooks")]
    assert fake.body_of("POST", "/admin/hooks") == {
        "type": "forgejo",
        "active": True,
        "events": [
            "issues",
            "issue_comment",
            "workflow_run_success",
            "workflow_run_failure",
            "workflow_run_cancelled",
            "workflow_run_skipped",
        ],
        "config": {
            "url": "http://backend:8000/api/v1/events/forgejo",
            "content_type": "json",
            "secret": "s3cret",
            "is_system_webhook": "true",
        },
    }


def test_a_secret_the_hook_was_not_made_with_replaces_the_hook() -> None:
    """As after a run that wrote a new secret to .env and stopped before it
    reached Forgejo: the next run finds the hook with the old secret."""
    fake = FakeForgejo()
    main.make_events_hook(fake, _values("old"), Summary())
    values = _values("new", made_for=events_hook.fingerprint("old"))

    main.make_events_hook(fake, values, Summary())

    assert fake.writes() == [
        ("POST", "/admin/hooks"),
        ("DELETE", "/admin/hooks/1"),
        ("POST", "/admin/hooks"),
    ]
    assert [hook["config"]["secret"] for hook in fake.hooks] == ["new"]
    assert values["UNICON_EVENT_HOOK_FOR"] == events_hook.fingerprint("new")


def test_a_hook_with_no_fingerprint_in_env_is_made_again() -> None:
    fake = FakeForgejo()
    fake.hooks.append(
        {"id": 3, "type": "forgejo", "config": {"url": events_hook.EVENTS_URL}}
    )

    made = events_hook.ensure(fake.forgejo(), TOKEN, "s3cret", made_for="")

    assert made is True
    assert fake.writes() == [("DELETE", "/admin/hooks/3"), ("POST", "/admin/hooks")]


def test_two_hooks_to_the_backend_become_one() -> None:
    fake = FakeForgejo()
    for number in (1, 2):
        fake.hooks.append(
            {"id": number, "type": "forgejo", "config": {"url": events_hook.EVENTS_URL}}
        )

    made = events_hook.ensure(
        fake.forgejo(), TOKEN, "s3cret", made_for=events_hook.fingerprint("s3cret")
    )

    assert made is True
    assert len(fake.hooks) == 1
    assert fake.writes() == [
        ("DELETE", "/admin/hooks/1"),
        ("DELETE", "/admin/hooks/2"),
        ("POST", "/admin/hooks"),
    ]


def test_a_hook_to_another_url_is_left_alone() -> None:
    fake = FakeForgejo()
    fake.hooks.append(
        {"id": 7, "type": "forgejo", "config": {"url": "http://elsewhere/hook"}}
    )

    events_hook.ensure(fake.forgejo(), TOKEN, "s3cret", made_for="")

    assert [hook["config"]["url"] for hook in fake.hooks] == [
        "http://elsewhere/hook",
        events_hook.EVENTS_URL,
    ]

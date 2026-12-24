"""The action copies: a public copy of each action with Actions off and its
`main` pushed to the pin.
"""

from __future__ import annotations

import base64

from bootstrap import actions
from bootstrap.forgejo import Forgejo
from bootstrap.platform_repos import PlatformRepos
from tests.deploy.forgejo_fake import FakeForgejo

TOKEN = "provisioning-token"
ACCOUNT = ("unicon-backend", TOKEN)


def _copy(fake: FakeForgejo) -> list[tuple[str, bool]]:
    forgejo = Forgejo(fake, "forgejo")
    return list(actions.copy_actions(forgejo, PlatformRepos(forgejo, TOKEN), ACCOUNT))


def test_each_action_is_copied_public_with_actions_off_and_main_at_the_pin() -> None:
    fake = FakeForgejo()

    assert _copy(fake) == [(copy, True) for copy in actions.PINS]

    assert fake.visibility == {"actions": "public", "forgejo": "public"}
    for copy, (_, pin) in actions.PINS.items():
        assert not fake.repos[copy].private
        assert not fake.repos[copy].has_actions
        assert fake.repos[copy].head == pin
    pushed = [arguments[-3:] for arguments, _ in fake.pushes]
    assert pushed == [
        (upstream, pin, f"http://localhost:3000/{copy}.git")
        for copy, (upstream, pin) in actions.PINS.items()
    ]
    basic = base64.b64encode(f"unicon-backend:{TOKEN}".encode()).decode()
    for arguments, stdin in fake.pushes:
        assert stdin == f"Authorization: Basic {basic}\n"
        assert not any(TOKEN in each or basic in each for each in arguments)


def test_a_rerun_pushes_only_a_copy_whose_main_moved() -> None:
    fake = FakeForgejo()
    _copy(fake)
    fake.repos["actions/checkout"].head = "0" * 40
    fake.pushes.clear()
    fake.requests.clear()

    assert _copy(fake) == [(copy, copy == "actions/checkout") for copy in actions.PINS]
    assert [arguments[-2] for arguments, _ in fake.pushes] == [
        actions.PINS["actions/checkout"][1]
    ]
    assert fake.writes() == []

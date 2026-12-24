"""The development stack's runner: the labels bootstrap writes for it and
its registration at Forgejo with Forgejo's own command."""

from __future__ import annotations

import json

from bootstrap import runners
from tests.deploy.forgejo_fake import FakeForgejo

SMALL = runners.Spec(memory_mb=2900, cores=2, disk_gb=3)


def test_the_exec_runners_labels_are_plain_names_and_say_it_is_ours() -> None:
    written = runners.labels(SMALL)

    assert written.keys() == {"DEV_RUNNER_EXEC_LABELS"}
    found = json.loads(written["DEV_RUNNER_EXEC_LABELS"])
    assert found[0] == "mem-1gb"
    assert "ours" in found
    assert not any(":" in label for label in found)


def test_a_runner_is_reconfigured_when_its_labels_or_secret_differ() -> None:
    before = runners.labels(SMALL) | runners.identity("a" * 40)
    after = runners.labels(runners.Spec(memory_mb=2900, cores=4, disk_gb=3))

    assert runners.reconfigured(before, before) == set()
    assert runners.reconfigured({}, before) == {"runner-exec"}
    assert runners.reconfigured(before, before | after) == {"runner-exec"}
    assert runners.reconfigured(before, before | runners.identity("b" * 40)) == {
        "runner-exec"
    }


def test_the_secret_is_kept_and_the_uuid_follows_it() -> None:
    made = runners.identity(None)
    kept = runners.identity(made["DEV_RUNNER_EXEC_SECRET"])

    assert kept == made
    secret = made["DEV_RUNNER_EXEC_SECRET"]
    assert made["DEV_RUNNER_EXEC_UUID"] == runners.uuid_of(secret)


def test_the_runner_is_registered_with_forgejos_own_command_on_every_run() -> None:
    fake = FakeForgejo()
    secret = runners.new_secret()

    runners.register(fake.forgejo(), secret, "dev-exec", ["mem-1gb", "ours"])
    runners.register(fake.forgejo(), secret, "dev-exec", ["mem-1gb", "ours"])

    assert len(fake.commands) == 2
    arguments, user, stdin = fake.commands[0]
    assert arguments == (
        "forgejo",
        "forgejo-cli",
        "actions",
        "register",
        "--secret-stdin=true",
        "--name",
        "dev-exec",
        "--labels",
        "mem-1gb,ours",
    )
    assert user == "git"
    assert stdin == secret
    assert secret not in " ".join(arguments)


def test_the_secret_is_forty_hex_characters_and_names_the_runners_uuid() -> None:
    secret = runners.new_secret()

    assert len(secret) == 40
    assert int(secret, 16) >= 0
    assert runners.uuid_of("0123456789abcdef" + "0" * 24) == (
        "30313233-3435-3637-3839-616263646566"
    )

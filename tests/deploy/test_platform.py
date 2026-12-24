"""The platform org and its package store, which bootstrap makes."""

from __future__ import annotations

from bootstrap import main
from bootstrap.summary import Summary
from tests.deploy.forgejo_fake import FakeForgejo

TOKEN = "provisioning-token"


def _seed(fake: FakeForgejo) -> None:
    values = {"UNICON_FORGEJO_ADMIN_TOKEN": TOKEN}
    main.seed_platform(fake, values, Summary())


def test_the_platform_org_is_public_and_made_by_the_platform_account() -> None:
    fake = FakeForgejo()

    _seed(fake)

    assert fake.body_of("POST", "/orgs") == {
        "username": "unicon",
        "description": "Unicon's own repositories",
        "visibility": "public",
        "repo_admin_change_team_access": False,
    }
    assert fake.body_of("POST", "/orgs/unicon/repos") == {
        "name": "packages",
        "private": False,
        "default_branch": "main",
        "auto_init": True,
    }


def test_an_existing_private_package_store_is_made_public() -> None:
    """A job fetches the pieces from it with no credential."""
    fake = FakeForgejo()
    store = fake.seed("unicon/packages")
    store.private = True

    _seed(fake)

    assert store.private is False
    assert fake.body_of("PATCH", "/repos/unicon/packages") == {"private": False}

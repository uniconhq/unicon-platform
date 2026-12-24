"""The addresses `.env` gives: the two public ones, which bootstrap and the
compose files put a path after, and the https front's."""

from __future__ import annotations

from pathlib import Path

import pytest

from bootstrap import envfile, main

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


ADDRESSES = {
    "UNICON_PUBLIC_URL": "https://unicon.example.org",
    "FORGEJO_PUBLIC_URL": "https://forgejo.example.org:8443",
}


def test_forgejos_host_and_port_are_those_of_its_address() -> None:
    given = envfile.defaults(DEPLOY) | ADDRESSES

    main.derive_values(given, development=False)

    assert given["FORGEJO_DOMAIN"] == "forgejo.example.org"
    assert given["FORGEJO_PUBLIC_PORT"] == "8443"


@pytest.mark.parametrize("key", ADDRESSES)
def test_an_address_with_a_slash_at_the_end_is_refused(key: str) -> None:
    """With it, Forgejo is told the sign-in answer goes to
    `https://unicon.example.org//api/v1/auth/callback`, and refuses every
    sign-in, as Unicon asks for the one without."""
    given = envfile.defaults(DEPLOY) | ADDRESSES
    given[key] += "/"

    with pytest.raises(ValueError, match=f"{key} ends in a slash"):
        main.derive_values(given, development=False)


@pytest.mark.parametrize("front", ["", "10.0.0.5", "10.0.0.0/24", "2001:db8::5"])
def test_one_address_or_network_may_be_the_https_front(front: str) -> None:
    main.derive_values(
        envfile.defaults(DEPLOY) | {"UNICON_TRUSTED_FRONT": front}, development=False
    )


@pytest.mark.parametrize(
    "front",
    ["0.0.0.0/0", "::/0", "lb.example.org", "10.0.0.5, 10.0.0.6", "10.0.0.5/24"],
)
def test_a_front_that_is_everybody_or_no_address_is_refused(front: str) -> None:
    """Trusting everybody lets each visitor say who they are, and nginx starts
    on neither a list nor most names."""
    given = envfile.defaults(DEPLOY) | {"UNICON_TRUSTED_FRONT": front}

    with pytest.raises(ValueError, match="UNICON_TRUSTED_FRONT"):
        main.derive_values(given, development=False)

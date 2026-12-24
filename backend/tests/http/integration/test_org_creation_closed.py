"""With `UNICON_ORG_CREATION_OPEN` off, no route makes an org, and the
operator's command still does.
"""

import httpx
import pytest

from tests.http.integration.conftest import ORIGIN, Command, sign_in
from unicon.testing import FakeAdapters, Settings


@pytest.fixture
def settings(settings: Settings) -> Settings:
    """Unicon's test settings with org creation closed."""
    return settings.model_copy(update={"org_creation_open": False})


async def test_creating_an_org_is_refused_while_creation_is_closed(
    client: httpx.AsyncClient, fake: FakeAdapters
) -> None:
    await sign_in(client, fake)

    refused = await client.post("/api/v1/orgs", json={"name": "acme"}, headers=ORIGIN)

    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"
    assert "does not let people make orgs" in refused.json()["detail"]
    assert "acme" not in fake.state.orgs


async def test_the_operator_still_makes_one(
    unicon: Command, fake: FakeAdapters, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await unicon(["create-org", "acme", "--admin", "ada"])

    assert code == 0
    assert capsys.readouterr().out.startswith("Org acme made")
    assert "acme" in fake.state.orgs

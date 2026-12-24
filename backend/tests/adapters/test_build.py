"""`build` picks the fakes for `UNICON_GIT_HOST=fake`, the in-memory CI with
them, and Forgejo Actions for `UNICON_GIT_HOST=forgejo`.
"""

from unicon.adapters import build
from unicon.adapters.ci.fake import FakeGrading
from unicon.adapters.ci.forgejo import ForgejoGrading
from unicon.settings import ForgejoSettings, S3Settings
from unicon.testing import settings_for_tests


def test_the_fakes_grade_with_the_in_memory_ci() -> None:
    adapters = build(settings_for_tests(), sign_in_redirect_uri="http://app.test/cb")

    assert isinstance(adapters.grading, FakeGrading)


async def test_forgejo_grades_with_forgejo_actions() -> None:
    settings = settings_for_tests(
        git_host="forgejo",
        forgejo_public_url="http://forgejo.test",
        artifact_max_bytes=1024**3,
        forgejo=ForgejoSettings(
            internal_url="http://forgejo:3000",
            admin_token="admin",
            oauth_client_id="client",
            oauth_client_secret="secret",
            platform_account="platform",
        ),
        s3=S3Settings(
            endpoint="http://garage:3900",
            access_key="key",
            secret_key="secret",
        ),
    )

    adapters = build(settings, sign_in_redirect_uri="http://app.test/cb")

    assert isinstance(adapters.grading, ForgejoGrading)
    await adapters.aclose()

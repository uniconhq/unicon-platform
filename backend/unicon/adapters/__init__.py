"""The adapters behind the port, one group per service outside the platform,
with `fake` in each for tests. Nothing in `domain`, `services` or `db`
imports this package; `build` is how the runtime gets its `Adapters`, one of
each joined into one, and the only place that joins them.
"""

from pathlib import Path

from unicon.adapters.ci.fake import FakeCi
from unicon.adapters.ci.forgejo import ForgejoCi
from unicon.adapters.fakes import FakeAdapters
from unicon.adapters.git_host.forgejo import ForgejoGitHost
from unicon.adapters.mail.smtp import NoMail, SmtpMail
from unicon.adapters.objects.s3 import S3Objects
from unicon.adapters.registries import EnvironmentResolver
from unicon.domain.errors import Misconfigured
from unicon.port import Adapters, MailPort, ObjectStore
from unicon.settings import Settings


class JoinedAdapters:
    """One `Adapters` from its parts. Its name is the git host's, as the logs
    have always read.
    """

    def __init__(
        self,
        *,
        git: ForgejoGitHost,
        ci: ForgejoCi | FakeCi,
        objects: ObjectStore,
        mail: MailPort,
        resolve_cache: Path = Path("/tmp/unicon-resolve"),
    ) -> None:
        self.identity = git.identity
        self.orgs = git.orgs
        self.content = git.content
        self.workspaces = git.workspaces
        self.threads = git.threads
        self.workflows = git.workflows
        self.uploads = git.uploads
        self.grading = ci.grading
        self.machines = ci.machines
        self.objects = objects
        self.packages = EnvironmentResolver(resolve_cache)
        self.mail = mail
        self._git = git
        self._ci = ci

    @property
    def name(self) -> str:
        return self._git.name

    async def aclose(self) -> None:
        await self._git.aclose()
        await self._ci.aclose()


def build(settings: Settings, *, sign_in_redirect_uri: str) -> Adapters:
    """The adapters `UNICON_GIT_HOST` picks, configured from the settings.
    `sign_in_redirect_uri` is where the host sends a browser back to after
    sign-in.
    """
    if settings.git_host == "fake":
        if settings.forgejo_public_url is None:
            return FakeAdapters(sign_in_redirect_uri=sign_in_redirect_uri)
        return FakeAdapters(
            public_url=str(settings.forgejo_public_url),
            sign_in_redirect_uri=sign_in_redirect_uri,
        )
    forgejo, s3 = settings.forgejo, settings.s3
    if forgejo is None or s3 is None or settings.forgejo_public_url is None:
        raise Misconfigured("UNICON_GIT_HOST=forgejo without its settings")
    git = ForgejoGitHost(
        forgejo,
        public_url=str(settings.forgejo_public_url),
        sign_in_redirect_uri=sign_in_redirect_uri,
    )
    # The git host's and the CI's calls share one pool; uploads into the
    # large-file store have another, and the CI's artifact downloads a third.
    ci = ForgejoCi(git.client, bulk=git.downloads, platform_account=forgejo.platform_account)
    return JoinedAdapters(
        git=git,
        ci=ci,
        objects=S3Objects(
            s3, public_url=str(settings.public_url), machine_url=str(settings.forgejo_public_url)
        ),
        mail=SmtpMail(settings.mail) if settings.mail else NoMail(),
        resolve_cache=settings.resolve_cache,
    )

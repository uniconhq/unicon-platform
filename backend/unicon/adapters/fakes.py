"""The fakes joined into the one `Adapters` tests use, all in one world, so one
call log holds every call in order. A test reads and turns the CI's records
as `ci`, and the git host's as `state`.
"""

from unicon.adapters.ci.fake import FakeCi
from unicon.adapters.fake_world import FakeWorld
from unicon.adapters.git_host.fake import FakeGitHost
from unicon.adapters.mail.fake import FakeMail
from unicon.adapters.objects.fake import FakeObjects
from unicon.adapters.registries.fake import FakePackages
from unicon.domain.clock import Clock


class FakeAdapters(FakeGitHost):
    def __init__(
        self,
        *,
        public_url: str = "http://forgejo.test",
        sign_in_redirect_uri: str = "http://app.test/api/v1/auth/callback",
        clock: Clock | None = None,
    ) -> None:
        world = FakeWorld(clock)
        super().__init__(
            public_url=public_url, sign_in_redirect_uri=sign_in_redirect_uri, world=world
        )
        self.ci = FakeCi(world)
        self.grading = self.ci.grading
        self.machines = self.ci.machines
        self.objects = FakeObjects(world.clock)
        self.uploads.lfs = self.objects.lfs
        self.mail = FakeMail()
        self.packages = FakePackages()

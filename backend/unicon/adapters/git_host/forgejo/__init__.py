"""The git host's areas over Forgejo, assembled from one area object per
port area over three shared collaborators: `Users`, `Repos` and `Teams`.
"""

from unicon.adapters.forgejo_http import ForgejoAuth, Http
from unicon.adapters.git_host.forgejo.content import ForgejoContent
from unicon.adapters.git_host.forgejo.identity import ForgejoIdentity
from unicon.adapters.git_host.forgejo.oauth import OAuth
from unicon.adapters.git_host.forgejo.orgs import ForgejoOrgs
from unicon.adapters.git_host.forgejo.repos import Repos
from unicon.adapters.git_host.forgejo.teams import Teams
from unicon.adapters.git_host.forgejo.threads import ForgejoThreads
from unicon.adapters.git_host.forgejo.uploads import ForgejoUploads
from unicon.adapters.git_host.forgejo.users import Users
from unicon.adapters.git_host.forgejo.workflows import ForgejoWorkflows
from unicon.adapters.git_host.forgejo.workspaces import ForgejoWorkspaces
from unicon.adapters.http import BULK_CALLS, BULK_TIMEOUT, new_client
from unicon.settings import ForgejoSettings


class ForgejoGitHost:
    def __init__(
        self,
        config: ForgejoSettings,
        *,
        public_url: str,
        sign_in_redirect_uri: str,
        client: Http | None = None,
        bulk: Http | None = None,
    ) -> None:
        """Assemble the areas over Forgejo. `client` replaces the HTTP
        client, which is how a test puts a recording transport under the
        whole adapter, and `bulk` the one uploads into the large-file store
        go over, the same as `client` when only that is given. The CI's
        artifact downloads have a client of their own (`downloads`), so
        uploads that take up to an hour never hold up a grading's results.
        Closing this closes them all.
        """
        token = config.admin_token.get_secret_value()
        internal_url = str(config.internal_url or public_url)
        auth = ForgejoAuth(token)
        http = client or Http(new_client(internal_url), auth)
        self._client = http
        self._bulk = (
            bulk
            or client
            or Http(new_client(internal_url, timeout=BULK_TIMEOUT, calls=BULK_CALLS), auth)
        )
        self._downloads = client or Http(new_client(internal_url, calls=BULK_CALLS), auth)

        users = Users(http)
        repos = Repos(http, platform_account=config.platform_account, public_url=public_url)
        teams = Teams(http)
        oauth = OAuth(
            http,
            public_url=public_url,
            client_id=config.oauth_client_id,
            client_secret=config.oauth_client_secret.get_secret_value(),
            redirect_uri=sign_in_redirect_uri,
        )

        self.identity = ForgejoIdentity(
            oauth, users, public_url=public_url, sign_ups_open=config.registration_open
        )
        self.orgs = ForgejoOrgs(http, teams, users, platform_account=config.platform_account)
        self.content = ForgejoContent(repos, teams, users)
        self.workspaces = ForgejoWorkspaces(repos, users, teams)
        self.threads = ForgejoThreads(http)
        self.uploads = ForgejoUploads(http, token, bulk=self._bulk)
        self.workflows = ForgejoWorkflows(repos, users)

    @property
    def name(self) -> str:
        return "forgejo"

    @property
    def client(self) -> Http:
        """The HTTP client the CI shares."""
        return self._client

    @property
    def bulk(self) -> Http:
        """The HTTP client uploads into the large-file store go over."""
        return self._bulk

    @property
    def downloads(self) -> Http:
        """The HTTP client the CI's artifact downloads go over."""
        return self._downloads

    async def aclose(self) -> None:
        await self._client.aclose()
        for own in {id(each): each for each in (self._bulk, self._downloads)}.values():
            if own is not self._client:
                await own.aclose()

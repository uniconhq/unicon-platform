"""The port: the one interface between this package and the services outside
it, in the platform's own words: a set of areas, each a `Protocol` in
its own module, composed into one `Adapters`.

Every reference the package stores is an opaque id the port hands out, and
nothing reads inside one. Every failure is one of five typed errors:
`NotFound`, `Forbidden`, `Conflict`, `Rejected` and `Unavailable`; retries
live inside the implementation, so a host that is busy reaches the package
only as `Unavailable` once they are used up. Operations done for a person
take the identity the call is made under, so the host records the change as
theirs and enforces their permissions underneath the platform's own. A
contest's and a task's files are the exception: the platform alone writes
them, naming the organiser who saved as the change's author, so the
package's role checks are the only gate there.
"""

from typing import Protocol, runtime_checkable

from unicon.port.content import ContentPort
from unicon.port.grading import GradingPort
from unicon.port.identity import IdentityPort
from unicon.port.machines import MachinePort
from unicon.port.mail import MailPort
from unicon.port.objects import ObjectStore
from unicon.port.orgs import OrgPort
from unicon.port.packages import PackageResolver
from unicon.port.threads import ThreadPort
from unicon.port.uploads import UploadPort
from unicon.port.workflows import WorkflowPort
from unicon.port.workspaces import WorkspacePort


@runtime_checkable
class Adapters(Protocol):
    @property
    def identity(self) -> IdentityPort: ...

    @property
    def orgs(self) -> OrgPort: ...

    @property
    def content(self) -> ContentPort: ...

    @property
    def workspaces(self) -> WorkspacePort: ...

    @property
    def threads(self) -> ThreadPort: ...

    @property
    def workflows(self) -> WorkflowPort: ...

    @property
    def grading(self) -> GradingPort: ...

    @property
    def machines(self) -> MachinePort: ...

    @property
    def objects(self) -> ObjectStore: ...

    @property
    def packages(self) -> PackageResolver: ...

    @property
    def uploads(self) -> UploadPort: ...

    @property
    def mail(self) -> MailPort: ...

    @property
    def name(self) -> str:
        """Which implementation this is, for logs."""
        ...

    async def aclose(self) -> None:
        """Release whatever the implementation holds open."""
        ...

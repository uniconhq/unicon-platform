"""The shared types the actions take and return. The ids are opaque and built
from keys, never from names: a host never reads a name out of one.
"""

from unicon.domain.content import ConflictToken, Edit, Uploaded
from unicon.domain.identity import User
from unicon.domain.ids import ContestId, OrgId, PublicationId, TaskId, VersionId
from unicon.domain.invites import Grant, InviteStatus, MailStatus
from unicon.domain.names import Named
from unicon.domain.primitives import Colour
from unicon.domain.roles import Role, Scope, ScopeKind
from unicon.domain.sessions import Session
from unicon.domain.step_data import RunState

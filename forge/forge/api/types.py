"""The shared types the actions take and return. The ids are opaque and built
from keys, never from names: a host never reads a name out of one.
"""

from forge.domain.content import ConflictToken, Edit, Uploaded
from forge.domain.identity import User
from forge.domain.ids import ContestId, OrgId, PublicationId, TaskId, VersionId
from forge.domain.invites import Grant, InviteStatus, MailStatus
from forge.domain.names import Named
from forge.domain.primitives import Colour
from forge.domain.roles import Role, Scope, ScopeKind
from forge.domain.sessions import Session
from forge.domain.step_data import RunState

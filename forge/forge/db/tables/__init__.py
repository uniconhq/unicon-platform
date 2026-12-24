"""The tables the platform owns: what a git host cannot hold. `metadata` is the
metadata with every one of them on it, which is what the migrations and the
tests compare against; reading it from here is what puts them there.
"""

from forge.db.base import Base
from forge.db.tables.contestants import Contestant, ContestantMember
from forge.db.tables.entries import Entry
from forge.db.tables.environment_preparations import EnvironmentPreparation
from forge.db.tables.freeze_ends import FreezeEnd
from forge.db.tables.gradings import Grading
from forge.db.tables.invites import Invite
from forge.db.tables.marks import Mark
from forge.db.tables.names import Name
from forge.db.tables.part_uploads import PartUpload
from forge.db.tables.regrades import Regrade
from forge.db.tables.releases import Release
from forge.db.tables.sessions import Session
from forge.db.tables.steps import StepOutput
from forge.db.tables.submissions import Submission
from forge.db.tables.uploads import Upload
from forge.db.tables.workflow_yanks import WorkflowYank

metadata = Base.metadata

"""The tables the platform owns: what a git host cannot hold. `metadata` is the
metadata with every one of them on it, which is what the migrations and the
tests compare against; reading it from here is what puts them there.
"""

from unicon.db.base import Base
from unicon.db.tables.contestants import Contestant, ContestantMember
from unicon.db.tables.entries import Entry
from unicon.db.tables.environment_preparations import EnvironmentPreparation
from unicon.db.tables.freeze_ends import FreezeEnd
from unicon.db.tables.gradings import Grading
from unicon.db.tables.invites import Invite
from unicon.db.tables.marks import Mark
from unicon.db.tables.names import Name
from unicon.db.tables.part_uploads import PartUpload
from unicon.db.tables.regrades import Regrade
from unicon.db.tables.releases import Release
from unicon.db.tables.sessions import Session
from unicon.db.tables.steps import StepOutput
from unicon.db.tables.submissions import Submission
from unicon.db.tables.uploads import Upload
from unicon.db.tables.workflow_yanks import WorkflowYank

metadata = Base.metadata

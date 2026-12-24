"""The save of a task, which publishes it when it is valid, its request
as the editor reads it back, and the publications it has.
"""

from forge.domain.declared_inputs import DeclaredInput
from forge.domain.publication_record import CheckRun, FailedCheck, FailedProgram, Publication
from forge.services.publications.task_files import TaskRequest
from forge.services.publications.task_files import read as read_request
from forge.services.tasks import list_publications
from forge.services.tasks.save import Draft, Preparing, Published, RequestEdit, restore, save
from forge.services.tasks.save.prepare import Preparation
from forge.services.tasks.save.prepare import interrupt as interrupt_preparations
from forge.services.tasks.save.prepare import read as preparation
from forge.services.tasks.workflow_form import WorkflowForm, workflow_form

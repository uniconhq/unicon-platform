"""Entering a mark for a submission's `entered` value, for the task's
managers and admins, and the grading queue, for its observers.
"""

from forge.services.results.entries import Entered, enter
from forge.services.results.entry_queue import Queued, QueuedContestant, QueuedMark, queue

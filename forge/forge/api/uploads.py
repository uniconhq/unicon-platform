"""Files on their way into a repository at the git host: a slot to upload one,
the upload's completion, and the door the proxy asks about.
"""

from forge.domain.uploads import Door, UploadStatus
from forge.services.uploads import Slot, Upload, complete, door, slot

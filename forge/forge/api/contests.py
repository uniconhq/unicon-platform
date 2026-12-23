"""Making a contest, listing an org's contests and reading one, for an
organiser the host's guard produced.
"""

from forge.domain.roles import contest_id_of
from forge.services.contests import Listed, create, list_contests, read

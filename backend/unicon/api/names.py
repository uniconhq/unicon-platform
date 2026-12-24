"""The names people give orgs, contests and tasks, and the ids they are
filed under. `scope_at` raises `NotFound` in fixed words when a part is not
there or not the caller's to see, so hidden and missing read alike.
"""

from unicon.domain.names import ScopeNames
from unicon.services.names import scope_at

"""The names people give orgs, contests and tasks, and the ids they are
filed under. `scope_at` raises `NotFound` in fixed words when a part is not
there or not the caller's to see, so hidden and missing read alike.
"""

from forge.domain.names import ScopeNames
from forge.services.names import scope_at

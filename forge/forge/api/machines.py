"""An org's grading machines, added, listed and removed by its admin, and
the platform's own, added by the operator.
"""

from forge.services.machines import NewMachine, OrgMachine, add, add_ours, listed, remove

"""The one structured logger. `setup` once at start; `get_logger` for every
record the host writes.
"""

from unicon.log import Logger, get_logger, setup

"""The process `apart` starts. It imports next to nothing of its own, since it
starts for each piece of work.
"""

import os
import pickle
import resource
import sys
from pathlib import Path
from typing import Any

MEMORY = 1280 * 1024 * 1024
"""The most address space the process may take. Linux holds it to this, macOS
does not. The largest an honest step was made to write takes 1,080 MB to read
(`step_artifact.OUTPUTS_TOTAL_MB`), where one emoji makes each character of the
text four bytes."""


def main() -> None:
    with os.fdopen(os.dup(1), "wb") as answer:
        # What the work prints is no answer.
        os.dup2(2, 1)
        os.nice(10)
        if sys.platform == "linux":
            # When the host runs out of memory, this process goes first.
            Path("/proc/self/oom_score_adj").write_text("1000")
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        work, args, kwargs = pickle.load(sys.stdin.buffer)
        found: tuple[Any, Exception | None]
        try:
            found = work(*args, **kwargs), None
        except MemoryError:
            raise
        except Exception as raised:  # noqa: BLE001 - `apart` raises it again
            found = None, raised
        pickle.dump(found, answer)


if __name__ == "__main__":
    main()

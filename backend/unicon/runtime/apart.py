"""Work on what a stranger wrote, done in a process of its own (`apart`): no
content takes this process's memory or time, however it was made, and one that
kills its reader kills nothing else. The process does the one piece of work
and ends.
"""

import asyncio
import pickle
import sys
from collections.abc import Callable


class Died(Exception):
    """The process ran out of its memory or its time, or was killed."""


async def apart[**P, R](
    seconds: float, work: Callable[P, R], *args: P.args, **kwargs: P.kwargs
) -> R:
    """What `work`, a function of a module, returns or raises. `Died` when it
    does neither."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "unicon.runtime.apart_child",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(seconds):
            answer, _ = await process.communicate(pickle.dumps((work, args, kwargs)))
    except TimeoutError:
        raise Died from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise Died
    returned: R
    returned, raised = pickle.loads(answer)
    if raised is not None:
        raise raised
    return returned

"""A request's body handed to Unicon as it arrived, for the events hook.
A signature admits it, so the body is read raw, and only up to a
bound, since nothing checks who sent it until it is read.
"""

from fastapi import Request

from unicon.api.errors import UniconError


class PayloadTooLarge(UniconError):
    code = "payload_too_large"


async def body(request: Request, limit: int, what: str) -> bytes:
    """`what` names the body in the refusal, as in "An event's body"."""
    declared = request.headers.get("content-length", "")
    if declared.isascii() and declared.isdigit() and int(declared) > limit:
        raise _too_large(limit, what)
    received = bytearray()
    async for chunk in request.stream():
        received.extend(chunk)
        if len(received) > limit:
            raise _too_large(limit, what)
    return bytes(received)


def _too_large(limit: int, what: str) -> PayloadTooLarge:
    return PayloadTooLarge(f"{what} is at most {limit} bytes.")

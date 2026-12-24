"""The question the proxy asks before it lets a person's upload through.

Before nginx reads a byte of the body it makes a side request here with the
browser's headers (`auth_request`). The answer names where at Forgejo the
bytes go and what credential to present there; nginx swaps that in for
whatever the browser sent, so the browser never sees either, and a file of
any size passes through the proxy and never through this process.

The proxy never routes this from outside and it is left out of the OpenAPI
document. Everything the door refuses is 403 with no reason.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Response, status

from unicon.domain.errors import Forbidden
from unicon.http.deps import CurrentSession
from unicon.services import uploads

PATH = "/-/uploads/door"
PATH_HEADER = "X-Forgejo-Path"
AUTHORIZATION_HEADER = "X-Forgejo-Authorization"
REFUSED = "That upload cannot be sent. Start the upload again."

router = APIRouter(include_in_schema=False)


@router.get(PATH, status_code=status.HTTP_204_NO_CONTENT)
async def upload_door(
    session: CurrentSession,
    response: Response,
    original_uri: Annotated[str, Header(alias="X-Original-URI")] = "",
    upload_length: Annotated[str, Header(alias="X-Upload-Length")] = "",
) -> None:
    door = await uploads.door(session, _upload_of(original_uri), length=_length_of(upload_length))
    response.headers[PATH_HEADER] = door.path
    response.headers[AUTHORIZATION_HEADER] = door.authorization


def _upload_of(original_uri: str) -> uuid.UUID:
    """The proxy matches the shape of the path before it asks, so anything
    else here is a request that did not come through it.
    """
    path = original_uri.split("?", 1)[0]
    try:
        return uuid.UUID(path.rsplit("/", 1)[-1])
    except ValueError:
        raise Forbidden(REFUSED) from None


def _length_of(upload_length: str) -> int:
    if not upload_length.isascii() or not upload_length.isdigit():
        raise Forbidden(REFUSED)
    return int(upload_length)

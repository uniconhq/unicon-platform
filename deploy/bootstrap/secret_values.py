"""The random values the stack runs on, in the shape each consumer expects.

Forgejo's own secrets are generated here too: compose overwrites its app.ini on
every start, so Forgejo would get new ones every restart.
"""

import base64
import secrets
import string

_ALPHANUMERIC = string.ascii_letters + string.digits


def password() -> str:
    """URL-safe, because several of these end up inside connection strings."""
    return secrets.token_urlsafe(24)


def opaque_token() -> str:
    return secrets.token_hex(32)


def forgejo_secret_key() -> str:
    """It encrypts what Forgejo stores in its database, so it must never
    change under a live instance."""
    return "".join(secrets.choice(_ALPHANUMERIC) for _ in range(64))


def forgejo_jwt_secret() -> str:
    """Forgejo decodes these with Go's RawURLEncoding, so padding would be
    rejected."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()


def key_32_bytes() -> str:
    """Padded, so that Python's base64.urlsafe_b64decode reads it back."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def garage_rpc_secret() -> str:
    """32 bytes as hex, the only form Garage takes."""
    return secrets.token_hex(32)

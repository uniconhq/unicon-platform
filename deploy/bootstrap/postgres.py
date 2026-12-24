"""Keeping the database role passwords in step with .env.generated. postgres/init
only runs on an empty data directory, so one made again while the volume
survived would leave passwords nobody can use. The container socket trusts
local connections, so this works whatever the superuser password is.
"""

from __future__ import annotations

from bootstrap.compose import Compose

ROLES = ("forgejo", "unicon")


def sync_role_passwords(
    compose: Compose, service: str, passwords: dict[str, str]
) -> None:
    """The statements go over stdin rather than --command, so no password
    shows up in the container process list."""
    statements = "".join(
        f"ALTER ROLE {role} WITH PASSWORD '{_quote(passwords[role])}';\n"
        for role in ROLES
    )
    compose.execute(
        service,
        "psql",
        "--username",
        "postgres",
        "--dbname",
        "postgres",
        "--quiet",
        "-v",
        "ON_ERROR_STOP=1",
        stdin=statements,
    )


def _quote(password: str) -> str:
    """Passwords here are generated URL-safe so this never fires, but a
    password typed there by hand should not be able to end the statement.
    """
    return password.replace("'", "''")

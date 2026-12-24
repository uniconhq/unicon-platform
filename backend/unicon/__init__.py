"""Unicon's backend. `http` answers the browser, and everything under it
knows what a contest is and nothing about HTTP.

What each part is:

    http        the routes, the cookies, what a route takes and answers with;
                calls the services
    services    the actions and their building blocks; composes domain, db and the port
    domain      the types and the clock; imports nothing else in this package
    db          the tables and migrations
    port        the interface the git host, the CI, the store and mail are called through
    adapters/   the adapters behind the port, a group per service: git_host/, ci/,
                objects/, mail/ and registries/, joined by build
    runtime     how a call runs: the context, @action, the setup and its loops

`domain`, `services` and `db` never import `adapters`, and only `runtime` and
`unicon.testing` build them; the adapter groups never import each other,
`services` or `db`, and the fakes never import `runtime`. import-linter
contracts in `pyproject.toml` fail the build on a leak.

Of these, only the command, `cli`, imports `http`. A route never reaches the
database or an adapter. It calls an action, whose first argument is the
caller's session. The other service functions take the call's `Context`
instead, which a route does not have, so mypy refuses a route that calls one.
"""

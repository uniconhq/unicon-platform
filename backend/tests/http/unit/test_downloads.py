"""A download's address names a task by the names its route was reached by, not
its keys, which the download's route would not find; and each address is one
route's."""

import pytest
from starlette.routing import compile_path

from tests.conftest import served_routes
from unicon.domain.roles import Scope
from unicon.http.downloads import submitted, task_downloads, task_file
from unicon.http.main import create_app


def test_a_tasks_address_is_by_its_names_each_part_quoted() -> None:
    scope = Scope("k1", "k2", "k3", label="acme/spring/sum")

    assert task_downloads(scope) == "/-/downloads/acme/spring/sum"
    assert task_file(scope, "abc", "data/a b.txt") == (
        "/-/downloads/acme/spring/sum/versions/abc/data/a%20b.txt"
    )
    assert task_file(scope, None, "task.yaml") is None
    assert submitted({"code": {"files": ["files/a#b.py"]}}, "/at") == {
        "code": {"files": [{"path": "files/a#b.py", "href": "/at/files/a%23b.py"}]}
    }


@pytest.mark.parametrize(
    ("address", "route"),
    [
        ("acme/spring/sum/3/files/code/main.py", "downloadMySubmissionFile"),
        ("acme/spring/sum/3/runs/all/1/inputs/input", "downloadMySubmissionRunInput"),
        ("acme/spring/sum/contestants/x/3/files/code/main.py", "downloadContestantFile"),
        ("acme/spring/sum/versions/0a1/files/runs/1", "downloadTaskFile"),
        # An input or a group may be called `files`, and an org `workflows`.
        ("acme/spring/sum/inputs/files/a.py", "downloadTaskShownInput"),
        ("acme/spring/sum/runs/files/1/inputs/input", "downloadTaskRunInput"),
        ("workflows/spring/sum/versions/0a1/task.yaml", "downloadTaskFile"),
        ("workflows/bob/tuned/versions/v1/files/x.py", "downloadWorkflowVersion"),
        ("workflows/bob/tuned/draft/files/x.py", "downloadWorkflowDraft"),
    ],
)
def test_each_address_is_answered_by_the_route_of_its_kind(address: str, route: str) -> None:
    answering = [
        found.operation_id
        for path, found in served_routes(create_app())
        if compile_path(path)[0].match(f"/-/downloads/{address}")
    ]

    assert answering[0] == route

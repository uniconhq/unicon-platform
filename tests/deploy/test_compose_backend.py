"""The services in compose.services.yaml."""

from pathlib import Path

from ruamel.yaml import YAML

SERVICES = YAML(typ="safe").load(Path("deploy/compose.services.yaml").read_bytes())[
    "services"
]


def test_the_backend_is_stopped_only_after_it_finishes_its_work() -> None:
    """It takes 5 seconds to end its requests and 10 to end its work in the
    background, where Docker by itself kills it after 10."""
    assert SERVICES["backend"].get("stop_grace_period") == "20s"


def test_the_backend_reads_exec_from_a_copy_that_outlives_a_restart_of_docker() -> None:
    """Docker loses what is mounted from an image when it restarts."""
    copy, backend = SERVICES["backend-exec"], SERVICES["backend"]
    assert copy["image"] == "${UNICON_EXEC_SOURCE_IMAGE:?set by bootstrap}"
    [volume] = [each.removesuffix(":/exec") for each in copy["volumes"]]
    assert f"{volume}:/exec:ro" in backend["volumes"]
    waited = backend["depends_on"]["backend-exec"]["condition"]
    assert waited == "service_completed_successfully"
    copied = Path(copy["entrypoint"][1]).name
    assert backend["environment"]["UNICON_EXEC_DECLARATION"] == f"/exec/{copied}"
    mounts = [v for each in SERVICES.values() for v in each.get("volumes", [])]
    assert not [v for v in mounts if isinstance(v, dict) and v["type"] == "image"]


def test_no_service_can_fill_the_disk_with_its_log() -> None:
    """Docker's own default keeps a container's log without end, and Postgres,
    Forgejo and Garage stop together on a full disk."""
    uncapped = {
        name
        for name, service in SERVICES.items()
        if set(service.get("logging", {}).get("options", {}))
        != {"max-size", "max-file"}
    }
    assert uncapped == set()

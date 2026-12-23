"""The services in compose.yaml."""

from pathlib import Path

from ruamel.yaml import YAML

SERVICES = YAML(typ="safe").load(Path("compose.yaml").read_bytes())["services"]


def test_the_backend_is_stopped_only_after_it_finishes_its_work() -> None:
    """It takes 5 seconds to end its requests and 10 to end its work in the
    background, where Docker by itself kills it after 10."""
    assert SERVICES["backend"].get("stop_grace_period") == "20s"


def test_the_backend_reads_exec_from_the_image_its_jobs_run_in() -> None:
    backend = SERVICES["backend"]
    [mounted] = [each for each in backend["volumes"] if isinstance(each, dict)]
    assert mounted == {
        "type": "image",
        "source": "${EXEC_SOURCE_IMAGE:?set by bootstrap}",
        "target": "/exec",
        "image": {"subpath": "usr/local/lib/unicon-exec"},
    }
    declared = backend["environment"]["UNICON_EXEC_DECLARATION"]
    assert declared == f"{mounted['target']}/primitive.yaml"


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

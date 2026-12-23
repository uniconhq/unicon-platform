"""Garage: cluster layout, buckets and access keys, through the container's
own `garage json-api`, so the admin API needs no published port.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from bootstrap.compose import Compose, ComposeFailed

GARAGE_BINARY = "/garage"


class GarageError(Exception):
    """The Garage admin API refused something."""


@dataclass(frozen=True)
class AccessKey:
    access_key_id: str
    secret_access_key: str


class Garage:
    def __init__(self, compose: Compose, service: str) -> None:
        self._compose = compose
        self._service = service

    def _call(self, endpoint: str, payload: Any = None) -> Any:
        """Payloads here are bucket and key names, never secrets, so passing
        one as an argument is safe."""
        arguments = [GARAGE_BINARY, "json-api", endpoint]
        if payload is not None:
            arguments.append(json.dumps(payload))
        try:
            output = self._compose.execute(self._service, *arguments)
        except ComposeFailed as failure:
            raise GarageError(f"{endpoint}: {failure}") from failure
        # Garage writes its log to stderr, so only stdout is parsed.
        return json.loads(output) if output.strip() else None

    def ensure_layout(self) -> bool:
        """Give the single node a role. Returns True if this run applied it.

        A fresh node stores nothing, and answers /health with 503, until a
        layout is applied. On a one-node cluster the capacity only decides how
        partitions are spread, and there is nowhere else for them to go.
        """
        layout = self._call("GetClusterLayout")
        if layout["roles"]:
            return False

        status = self._call("GetClusterStatus")
        nodes = status["nodes"]
        if len(nodes) != 1:
            raise GarageError(f"expected exactly one Garage node, found {len(nodes)}")
        node = nodes[0]

        self._call(
            "UpdateClusterLayout",
            {
                "roles": [
                    {
                        "id": node["id"],
                        "zone": "unicon",
                        "capacity": node["dataPartition"]["available"],
                        "tags": [],
                    }
                ]
            },
        )
        self._call("ApplyClusterLayout", {"version": layout["version"] + 1})
        return True

    def ensure_bucket(self, alias: str) -> tuple[str, bool]:
        for existing in self._call("ListBuckets"):
            if alias in existing["globalAliases"]:
                return str(existing["id"]), False
        created = self._call("CreateBucket", {"globalAlias": alias})
        return str(created["id"]), True

    def expire_uploads(self, bucket_id: str) -> None:
        """Discard abandoned multipart and completed temporary uploads after a day."""
        self._call(
            "UpdateBucket",
            {
                "id": bucket_id,
                "body": {
                    "lifecycleRules": [
                        {
                            "ID": "abandoned-uploads",
                            "Status": "Enabled",
                            "Filter": {"Prefix": ""},
                            "AbortIncompleteMultipartUpload": {
                                "DaysAfterInitiation": 1
                            },
                            "Expiration": {"Days": 1},
                        }
                    ]
                },
            },
        )

    def ensure_key(self, name: str) -> tuple[AccessKey, bool]:
        """Garage lets an existing secret be read back, so a lost .env costs
        nothing here: the same key is recovered rather than replaced."""
        for existing in self._call("ListKeys"):
            if existing["name"] == name:
                info = self._call(
                    "GetKeyInfo", {"id": existing["id"], "showSecretKey": True}
                )
                return AccessKey(info["accessKeyId"], info["secretAccessKey"]), False
        created = self._call("CreateKey", {"name": name})
        return AccessKey(created["accessKeyId"], created["secretAccessKey"]), True

    def allow_read_write(self, bucket_id: str, access_key_id: str) -> None:
        self._call(
            "AllowBucketKey",
            {
                "bucketId": bucket_id,
                "accessKeyId": access_key_id,
                "permissions": {"read": True, "write": True, "owner": False},
            },
        )

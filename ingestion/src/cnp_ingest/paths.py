"""Paths inside the landing container, and run IDs. No Azure calls here."""

import re
from datetime import UTC, datetime
from uuid import uuid4

_SAFE_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _check(part: str) -> str:
    """Reject empty values, slashes and spaces before they reach a path."""
    if not _SAFE_PART.fullmatch(part):
        raise ValueError(f"Invalid path part: {part!r}")
    return part


def data_path(
    source: str,
    dataset: str,
    partition_col: str,
    partition_value: str,
    filename: str = "part-0000.parquet",
) -> str:
    """Return the path of a data file. Same inputs always give the same path."""
    partition = f"{_check(partition_col)}={_check(partition_value)}"
    return f"{_check(source)}/{_check(dataset)}/{partition}/{_check(filename)}"


def manifest_dir(source: str) -> str:
    """Return the folder that holds a source's manifests."""
    return f"_manifests/{_check(source)}"


def manifest_path(source: str, run_id: str) -> str:
    """Return the path of a run's manifest."""
    return f"{manifest_dir(source)}/{_check(run_id)}.json"


def new_run_id(now: datetime | None = None) -> str:
    """Return a sortable, unique run ID such as 20261221T183000Z-a1b2c3d4."""
    now = now or datetime.now(UTC)
    return f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"

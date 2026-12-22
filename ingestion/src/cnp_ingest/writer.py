"""Prepare data files and the run manifest for the landing container."""

import io
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq


@dataclass(frozen=True)
class LandedFile:
    """One data file that was written to landing."""

    path: str
    partition_value: str
    rows: int


def add_metadata(table: pa.Table, source_uri: str, run_id: str, ingested_at: datetime) -> pa.Table:
    """Return the table with the three lineage columns added."""
    n = table.num_rows
    timestamps = pa.array([ingested_at] * n, type=pa.timestamp("us", tz="UTC"))
    table = table.append_column("_ingested_at", timestamps)
    table = table.append_column("_source_uri", pa.array([source_uri] * n, type=pa.string()))
    return table.append_column("_run_id", pa.array([run_id] * n, type=pa.string()))


def to_parquet_bytes(table: pa.Table) -> bytes:
    """Return the table as the bytes of a Parquet file."""
    buffer = io.BytesIO()
    pq.write_table(table, buffer)
    return buffer.getvalue()


def build_manifest(
    source: str,
    run_id: str,
    source_uri: str,
    files: list[LandedFile],
    started_at: datetime,
    finished_at: datetime,
    extra: Mapping[str, Any] | None = None,
) -> dict:
    """Describe a finished run. Refuses to describe a run that landed nothing.

    `extra` holds source-specific fields (e.g. ISED's sha256); it may not replace a standard field.
    """
    if not files:
        raise ValueError("No files landed: a manifest would signal a false success")
    partitions = [f.partition_value for f in files]
    manifest = {
        "run_id": run_id,
        "source": source,
        "source_uri": source_uri,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "partition_min": min(partitions),
        "partition_max": max(partitions),
        "total_rows": sum(f.rows for f in files),
        "files": [asdict(f) for f in files],
    }
    clashes = set(extra or {}) & set(manifest)
    if clashes:
        raise ValueError(f"extra fields would replace standard manifest fields: {sorted(clashes)}")
    return {**manifest, **(extra or {})}

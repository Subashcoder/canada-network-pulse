"""Write files to the landing container: data first, manifest last."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import pyarrow as pa
from azure.core.exceptions import ResourceNotFoundError
from azure.identity import DefaultAzureCredential
from azure.storage.filedatalake import DataLakeServiceClient

from cnp_ingest.paths import data_path, manifest_dir, manifest_path, new_run_id
from cnp_ingest.writer import LandedFile, add_metadata, build_manifest, to_parquet_bytes


class Landing(Protocol):
    """The landing container: write, upload, check, list and read files by path."""

    def write(self, path: str, data: bytes) -> None: ...

    def upload_file(self, path: str, local_path: Path) -> None: ...

    def exists(self, path: str) -> bool: ...

    def list_paths(self, prefix: str) -> list[str]: ...

    def read(self, path: str) -> bytes: ...


UPLOAD_CHUNK_BYTES = 4 * 2**20


class AdlsLanding:
    """The real landing container in ADLS Gen2, reached with Entra ID."""

    def __init__(self, account_name: str, container: str = "landing") -> None:
        service = DataLakeServiceClient(
            account_url=f"https://{account_name}.dfs.core.windows.net",
            credential=DefaultAzureCredential(),
        )
        self._file_system = service.get_file_system_client(container)

    def write(self, path: str, data: bytes) -> None:
        self._file_system.get_file_client(path).upload_data(data, overwrite=True)

    def upload_file(self, path: str, local_path: Path) -> None:
        """Upload from disk in small pieces, so a large file never sits in memory.

        The SDK's default piece is 100 MiB, so a 74.5 MB ZIP went up as one request and timed
        out on a home connection (2026-12-22). 4 MiB pieces are short requests that the SDK
        retries one by one.
        """
        with open(local_path, "rb") as f:
            self._file_system.get_file_client(path).upload_data(
                f,
                length=Path(local_path).stat().st_size,
                overwrite=True,
                chunk_size=UPLOAD_CHUNK_BYTES,
                max_concurrency=4,
            )

    def exists(self, path: str) -> bool:
        return self._file_system.get_file_client(path).exists()

    def list_paths(self, prefix: str) -> list[str]:
        """Files (not folders) directly under `prefix`; empty if the folder doesn't exist."""
        try:
            return [
                p.name
                for p in self._file_system.get_paths(path=prefix, recursive=False)
                if not p.is_directory
            ]
        except ResourceNotFoundError:
            return []

    def read(self, path: str) -> bytes:
        return self._file_system.get_file_client(path).download_file().readall()


def write_manifest(
    landing: Landing,
    source: str,
    run_id: str,
    source_uri: str,
    files: list[LandedFile],
    started_at: datetime,
    extra: Mapping[str, Any] | None = None,
) -> dict:
    """Write the run's manifest. Call this only after every data file has been written."""
    manifest = build_manifest(
        source, run_id, source_uri, files, started_at, datetime.now(UTC), extra=extra
    )
    landing.write(manifest_path(source, run_id), json.dumps(manifest, indent=2).encode())
    return manifest


def latest_manifest(landing: Landing, source: str) -> dict | None:
    """The newest manifest for a source, or None. Run IDs start with a UTC timestamp, so the
    newest manifest is the one whose name sorts last."""
    paths = [p for p in landing.list_paths(manifest_dir(source)) if p.endswith(".json")]
    if not paths:
        return None
    return json.loads(landing.read(max(paths)))


def land_tables(
    landing: Landing,
    source: str,
    dataset: str,
    partition_col: str,
    source_uri: str,
    tables: Mapping[str, pa.Table],
    run_id: str | None = None,
) -> dict:
    """Write one Parquet file per partition, then the manifest. Returns the manifest."""
    run_id = run_id or new_run_id()
    started_at = datetime.now(UTC)
    files = []
    for partition_value, table in tables.items():
        table = add_metadata(table, source_uri, run_id, started_at)
        path = data_path(source, dataset, partition_col, partition_value)
        landing.write(path, to_parquet_bytes(table))
        files.append(LandedFile(path, partition_value, table.num_rows))

    return write_manifest(landing, source, run_id, source_uri, files, started_at)

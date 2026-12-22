"""Write files to the landing container: data first, manifest last."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Protocol

import pyarrow as pa
from azure.identity import DefaultAzureCredential
from azure.storage.filedatalake import DataLakeServiceClient

from cnp_ingest.paths import data_path, manifest_path, new_run_id
from cnp_ingest.writer import LandedFile, add_metadata, build_manifest, to_parquet_bytes


class Landing(Protocol):
    """Anything that can write bytes to a path in the landing container."""

    def write(self, path: str, data: bytes) -> None: ...

    def exists(self, path: str) -> bool: ...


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

    def exists(self, path: str) -> bool:
        return self._file_system.get_file_client(path).exists()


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

    manifest = build_manifest(source, run_id, source_uri, files, started_at, datetime.now(UTC))
    landing.write(manifest_path(source, run_id), json.dumps(manifest, indent=2).encode())
    return manifest

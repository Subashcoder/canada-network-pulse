import json

import pyarrow as pa
import pytest

from cnp_ingest.landing import land_tables, latest_manifest


class FakeLanding:
    """Records writes in memory instead of calling Azure."""

    def __init__(self, fail_on_call: int | None = None):
        self.writes: list[tuple[str, bytes]] = []
        self._fail_on_call = fail_on_call

    def write(self, path: str, data: bytes) -> None:
        if len(self.writes) + 1 == self._fail_on_call:
            raise OSError("simulated upload failure")
        self.writes.append((path, data))


TABLES = {
    "2026-12-01": pa.table({"test_id": ["a", "b"]}),
    "2026-12-02": pa.table({"test_id": ["c"]}),
}


def test_data_first_manifest_last():
    landing = FakeLanding()
    land_tables(landing, "mlab", "ndt7", "test_date", "bigquery://ndt7", TABLES, run_id="run-1")

    paths = [path for path, _ in landing.writes]
    assert paths == [
        "mlab/ndt7/test_date=2026-12-01/part-0000.parquet",
        "mlab/ndt7/test_date=2026-12-02/part-0000.parquet",
        "_manifests/mlab/run-1.json",
    ]
    manifest = json.loads(landing.writes[-1][1])
    assert manifest["total_rows"] == 3


class ListingLanding:
    """Just enough of a landing container for latest_manifest()."""

    def __init__(self, files: dict[str, bytes]):
        self.files = files

    def list_paths(self, prefix: str) -> list[str]:
        return [p for p in self.files if p.startswith(prefix + "/")]

    def read(self, path: str) -> bytes:
        return self.files[path]


def test_latest_manifest_is_the_newest_run():
    landing = ListingLanding(
        {
            "_manifests/ised/20261101T030000Z-aaaaaaaa.json": b'{"run": "november"}',
            "_manifests/ised/20261201T030000Z-bbbbbbbb.json": b'{"run": "december"}',
            "_manifests/mlab/20261231T000000Z-cccccccc.json": b'{"run": "other source"}',
        }
    )

    assert latest_manifest(landing, "ised") == {"run": "december"}


def test_latest_manifest_is_none_before_the_first_run():
    assert latest_manifest(ListingLanding({}), "ised") is None


def test_failed_upload_writes_no_manifest():
    landing = FakeLanding(fail_on_call=2)

    with pytest.raises(OSError):
        land_tables(landing, "mlab", "ndt7", "test_date", "bigquery://ndt7", TABLES)

    assert not any(path.startswith("_manifests/") for path, _ in landing.writes)

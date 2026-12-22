import io
from datetime import UTC, datetime

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cnp_ingest.writer import LandedFile, add_metadata, build_manifest, to_parquet_bytes

NOW = datetime(2026, 12, 21, 18, 30, tzinfo=UTC)


def test_metadata_survives_parquet_round_trip():
    table = pa.table({"test_id": ["a", "b"]})
    table = add_metadata(table, "bigquery://ndt7", "run-1", NOW)

    result = pq.read_table(io.BytesIO(to_parquet_bytes(table)))

    assert result.column_names == ["test_id", "_ingested_at", "_source_uri", "_run_id"]
    assert result["_run_id"].to_pylist() == ["run-1", "run-1"]
    assert result.schema.field("_ingested_at").type == pa.timestamp("us", tz="UTC")


def test_manifest_totals_and_range():
    files = [
        LandedFile("mlab/b.parquet", "2026-12-02", 5),
        LandedFile("mlab/a.parquet", "2026-12-01", 10),
    ]
    manifest = build_manifest("mlab", "run-1", "bigquery://ndt7", files, NOW, NOW)

    assert manifest["total_rows"] == 15
    assert manifest["partition_min"] == "2026-12-01"
    assert manifest["partition_max"] == "2026-12-02"


def test_manifest_adds_extra_fields():
    files = [LandedFile("ised/a.parquet", "2026-12-01", 3)]
    manifest = build_manifest(
        "ised", "run-1", "https://x", files, NOW, NOW, extra={"sha256": "abc"}
    )

    assert manifest["sha256"] == "abc"
    assert manifest["total_rows"] == 3


def test_extra_fields_cannot_replace_standard_ones():
    files = [LandedFile("ised/a.parquet", "2026-12-01", 3)]
    with pytest.raises(ValueError):
        build_manifest("ised", "run-1", "https://x", files, NOW, NOW, extra={"total_rows": 0})


def test_manifest_refuses_empty_run():
    with pytest.raises(ValueError):
        build_manifest("mlab", "run-1", "bigquery://ndt7", [], NOW, NOW)

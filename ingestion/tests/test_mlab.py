import json
import re
from datetime import date

import pyarrow as pa
import pytest

from cnp_ingest.mlab import (
    EXPECTED_COLUMNS,
    MAX_BYTES_BILLED,
    EmptyDayError,
    SchemaMismatchError,
    fetch_day,
    land_day,
    load_query,
)

RUN_DATE = date(2026, 12, 1)


def make_table(rows: int = 2, columns=EXPECTED_COLUMNS) -> pa.Table:
    return pa.table({name: [1] * rows for name in columns})


class FakeJob:
    def __init__(self, table: pa.Table):
        self._table = table
        self.to_arrow_kwargs: dict = {}

    def to_arrow(self, **kwargs) -> pa.Table:
        self.to_arrow_kwargs = kwargs
        return self._table


class FakeClient:
    """Records what would be sent to BigQuery and returns a canned result."""

    def __init__(self, table: pa.Table):
        self.job = FakeJob(table)
        self.sql = None
        self.job_config = None

    def query(self, query, job_config):
        self.sql = query
        self.job_config = job_config
        return self.job


class FakeLanding:
    def __init__(self):
        self.writes: list[tuple[str, bytes]] = []

    def write(self, path: str, data: bytes) -> None:
        self.writes.append((path, data))


# --- the SQL file ---------------------------------------------------------------------------


def test_query_pins_columns_and_filters_on_the_date_partition():
    sql = load_query()
    assert not re.search(r"select\s+\*", sql, re.IGNORECASE)
    assert "FROM `measurement-lab.ndt.ndt7`" in sql
    assert "WHERE date = @run_date" in sql


def test_no_ip_address_is_returned():
    assert not any(name.endswith("ip") or "_ip_" in name for name in EXPECTED_COLUMNS)


# --- fetch_day ------------------------------------------------------------------------------


def test_date_is_a_query_parameter_and_cost_is_capped():
    client = FakeClient(make_table())
    fetch_day(client, RUN_DATE)

    (param,) = client.job_config.query_parameters
    assert (param.name, param.type_, param.value) == ("run_date", "DATE", RUN_DATE)
    assert "2026-12-01" not in client.sql  # never pasted into the SQL text
    assert client.job_config.maximum_bytes_billed == MAX_BYTES_BILLED
    assert client.job.to_arrow_kwargs == {"create_bqstorage_client": False}


def test_unexpected_columns_fail_loudly():
    client = FakeClient(make_table(columns=EXPECTED_COLUMNS[:-1]))
    with pytest.raises(SchemaMismatchError):
        fetch_day(client, RUN_DATE)


# --- land_day -------------------------------------------------------------------------------


def test_land_day_writes_one_partition_then_the_manifest():
    landing = FakeLanding()
    manifest = land_day(FakeClient(make_table(rows=2)), landing, RUN_DATE, run_id="run-1")

    assert [path for path, _ in landing.writes] == [
        "mlab/ndt7/test_date=2026-12-01/part-0000.parquet",
        "_manifests/mlab/run-1.json",
    ]
    assert manifest["total_rows"] == 2
    assert json.loads(landing.writes[-1][1])["source_uri"].endswith("?date=2026-12-01")


def test_empty_day_lands_nothing():
    landing = FakeLanding()
    with pytest.raises(EmptyDayError):
        land_day(FakeClient(make_table(rows=0)), landing, RUN_DATE)
    assert landing.writes == []

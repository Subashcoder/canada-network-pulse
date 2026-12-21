from datetime import UTC, datetime

import pytest

from cnp_ingest.paths import data_path, manifest_path, new_run_id


def test_data_path():
    path = data_path("mlab", "ndt7", "test_date", "2026-12-01")
    assert path == "mlab/ndt7/test_date=2026-12-01/part-0000.parquet"


@pytest.mark.parametrize("bad", ["", "2026/12/01", "has space"])
def test_data_path_rejects_bad_values(bad):
    with pytest.raises(ValueError):
        data_path("mlab", "ndt7", "test_date", bad)


def test_run_id_starts_with_utc_time():
    run_id = new_run_id(datetime(2026, 12, 21, 18, 30, tzinfo=UTC))
    assert run_id.startswith("20261221T183000Z-")


def test_manifest_path():
    path = manifest_path("mlab", "abc")
    assert path == "_manifests/mlab/abc.json"


def test_run_ids_are_unique():
    now = datetime(2026, 12, 21, 18, 30, tzinfo=UTC)
    first = new_run_id(now)
    second = new_run_id(now)
    assert first != second

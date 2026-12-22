from datetime import date

import pytest

from cnp_ingest import cli
from cnp_ingest.mlab import EmptyDayError

D1, D2, D3 = date(2026, 1, 30), date(2026, 1, 31), date(2026, 2, 1)


class FakeLanding:
    def __init__(self, existing: set[str] = frozenset()):
        self.existing = existing

    def write(self, path: str, data: bytes) -> None:
        raise AssertionError("land_day is faked in these tests; nothing should be written")

    def exists(self, path: str) -> bool:
        return path in self.existing


class LandDayRecorder:
    """Stands in for mlab.land_day: records each day, and raises for days listed in `fail`."""

    def __init__(self):
        self.days: list[date] = []
        self.fail: dict[date, Exception] = {}

    def __call__(self, client, landing, day):
        self.days.append(day)
        if day in self.fail:
            raise self.fail[day]
        return {"total_rows": 10}


@pytest.fixture
def land(monkeypatch):
    recorder = LandDayRecorder()
    monkeypatch.setattr(cli.mlab, "land_day", recorder)
    return recorder


def quiet(_: str) -> None:
    pass


def test_days_includes_both_ends_and_crosses_months():
    assert list(cli.days(D1, D3)) == [D1, D2, D3]


def test_days_rejects_a_reversed_range():
    with pytest.raises(ValueError):
        list(cli.days(D3, D1))


def test_backfill_lands_every_day_in_order(land):
    result = cli.backfill_mlab(None, FakeLanding(), D1, D3, log=quiet)
    assert land.days == [D1, D2, D3]
    assert result.landed == [D1, D2, D3]


def test_skip_existing_skips_days_already_landed(land):
    landing = FakeLanding(existing={"mlab/ndt7/test_date=2026-01-31/part-0000.parquet"})
    result = cli.backfill_mlab(None, landing, D1, D3, skip_existing=True, log=quiet)
    assert land.days == [D1, D3]
    assert result.skipped == [D2]


def test_without_skip_existing_every_day_is_queried(land):
    landing = FakeLanding(existing={"mlab/ndt7/test_date=2026-01-31/part-0000.parquet"})
    cli.backfill_mlab(None, landing, D1, D3, log=quiet)
    assert land.days == [D1, D2, D3]


def test_empty_day_is_skipped_and_the_run_continues(land):
    land.fail[D2] = EmptyDayError("no rows")
    result = cli.backfill_mlab(None, FakeLanding(), D1, D3, log=quiet)
    assert result.landed == [D1, D3]
    assert result.empty == [D2]


def test_any_other_error_stops_the_run(land):
    land.fail[D2] = RuntimeError("auth or schema problem")
    with pytest.raises(RuntimeError):
        cli.backfill_mlab(None, FakeLanding(), D1, D3, log=quiet)
    assert land.days == [D1, D2]  # D3 never attempted


def test_dry_run_prints_the_plan_and_connects_to_nothing(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise AssertionError("dry run must not create clients")

    monkeypatch.setattr(cli.mlab, "make_client", boom)
    monkeypatch.setattr(cli, "AdlsLanding", boom)

    assert cli.main(["mlab", "--start", "2026-01-30", "--end", "2026-02-01", "--dry-run"]) == 0
    assert "3 days" in capsys.readouterr().out

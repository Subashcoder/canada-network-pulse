import json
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


# --- ised ------------------------------------------------------------------------------------


class HeadOnlyHttp:
    """Answers HEAD; any download is a test failure."""

    def head(self, url):
        return cli.ised.RemoteFile(
            etag='"v1"', last_modified="Tue, 01 Dec 2026 05:07:00 GMT", size=74_547_317
        )

    def download(self, url, dest):
        raise AssertionError("dry run must not download")


class ManifestLanding:
    """A lake holding at most one ISED manifest; any write is a test failure."""

    def __init__(self, manifest: dict | None = None):
        self.manifest = manifest

    def list_paths(self, prefix):
        return [f"{prefix}/20261201T000000Z-aaaaaaaa.json"] if self.manifest else []

    def read(self, path):
        return json.dumps(self.manifest).encode()

    def write(self, path, data):
        raise AssertionError("dry run must not write")


def run_ised_dry_run(monkeypatch, capsys, manifest):
    monkeypatch.setattr(cli, "AdlsLanding", lambda account: ManifestLanding(manifest))
    monkeypatch.setattr(cli.ised, "UrllibClient", HeadOnlyHttp)
    assert cli.main(["ised", "--account", "acct", "--dry-run"]) == 0
    return capsys.readouterr().out


def test_ised_dry_run_on_an_empty_lake_says_it_would_land(monkeypatch, capsys):
    out = run_ised_dry_run(monkeypatch, capsys, manifest=None)
    assert "2026-12-01" in out
    assert "would download and land" in out


def test_ised_dry_run_sees_an_unchanged_extract(monkeypatch, capsys):
    manifest = {"etag": '"v1"', "last_modified": "Tue, 01 Dec 2026 05:07:00 GMT"}
    out = run_ised_dry_run(monkeypatch, capsys, manifest)
    assert "Unchanged" in out


def test_ised_without_an_account_stops(monkeypatch, capsys):
    monkeypatch.delenv("CNP_LAKE_ACCOUNT", raising=False)
    assert cli.main(["ised", "--account", ""]) == 2


# --- statcan ---------------------------------------------------------------------------------


def test_statcan_without_files_stops(capsys):
    assert cli.main(["statcan", "--account", "acct"]) == 2
    assert "--boundaries" in capsys.readouterr().err


def test_statcan_with_a_missing_file_stops(tmp_path, capsys):
    missing = tmp_path / "nope.zip"
    assert cli.main(["statcan", "--account", "acct", "--population", str(missing)]) == 2
    assert "No such file" in capsys.readouterr().err


def run_statcan_dry_run(monkeypatch, capsys, tmp_path, manifest_for):
    """`manifest_for(sha)` returns the one manifest the lake holds, or None."""
    zip_path = tmp_path / "17100155-eng.zip"
    zip_path.write_bytes(b"pretend zip")
    sha = cli.ised.sha256_file(zip_path)
    lake = ManifestLanding(manifest_for(sha))
    monkeypatch.setattr(cli, "AdlsLanding", lambda account: lake)
    argv = ["statcan", "--account", "acct", "--population", str(zip_path), "--dry-run"]
    assert cli.main(argv) == 0
    return capsys.readouterr().out


def test_statcan_dry_run_on_an_empty_lake_says_it_would_land(monkeypatch, capsys, tmp_path):
    out = run_statcan_dry_run(monkeypatch, capsys, tmp_path, lambda sha: None)
    assert "csd_population" in out
    assert "would land" in out


def test_statcan_dry_run_sees_a_file_landed_before(monkeypatch, capsys, tmp_path):
    out = run_statcan_dry_run(
        monkeypatch,
        capsys,
        tmp_path,
        lambda sha: {"dataset": "csd_population", "sha256": sha},
    )
    assert "already landed" in out

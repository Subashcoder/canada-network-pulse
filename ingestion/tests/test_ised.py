"""ISED extractor tests. The fixture ZIP reproduces what profiling found in the real extract:
a UTF-8 BOM, `*` on some column names, empty values, contact columns, and a row whose address
holds commas inside quotes ISED didn't escape (`""12 Main St, Ottawa, ON K1A 0B1""`)."""

import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from cnp_ingest import ised
from cnp_ingest.ised import EXPECTED_HEADER, RemoteFile

STARRED = {
    "upload_date",
    "subservice_id",
    "licence_category",
    "area_id",
    "area_name",
    "account_number",
    "licensee_name",
}
CONTACT_VALUES = {
    "contact_name": "Jane Doe",
    "business_telephone": "613-555-0100",
    "email_address": "jane@example.com",
}
NOW = datetime(2026, 12, 22, 18, 0, tzinfo=UTC)
LAST_MODIFIED = "Tue, 01 Dec 2026 05:07:00 GMT"


def row(**values: str) -> list[str]:
    base = {name: f"{name}-v" for name in EXPECTED_HEADER} | CONTACT_VALUES
    base["reference_number"] = ""  # empty values must survive as ""
    base |= values
    return [base[name] for name in EXPECTED_HEADER]


def quoted(fields: list[str]) -> str:
    return ",".join(f'"{f}"' for f in fields)


def broken_line() -> str:
    """A row as ISED writes an address with commas: the outer quotes aren't escaped."""
    fields = [f'"{f}"' for f in row(licensee_name="Skysurf Canada Communications Inc.")]
    fields[EXPECTED_HEADER.index("location")] = '""12 Main St, Ottawa, ON K1A 0B1""'
    return ",".join(fields)


def make_zip(
    path: Path,
    good_rows: int = 2,
    bad_rows: int = 1,
    header: list[str] | None = None,
    extra_member: bool = False,
) -> Path:
    header = header or [n + "*" if n in STARRED else n for n in EXPECTED_HEADER]
    lines = [quoted(header)]
    lines += [quoted(row(record_id=f"R{i}")) for i in range(good_rows)]
    lines += [broken_line() for _ in range(bad_rows)]
    data = ("\r\n".join(lines) + "\r\n").encode("utf-8-sig")  # BOM, like the real file
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(ised.CSV_MEMBER, data)
        if extra_member:
            zf.writestr("readme.txt", "surprise")
    return path


class FakeHttp:
    def __init__(self, zip_path: Path, etag: str = '"v1"', size: int | None = None):
        self.zip_path = zip_path
        self.etag = etag
        self.size = zip_path.stat().st_size if size is None else size
        self.downloads = 0

    def head(self, url: str) -> RemoteFile:
        return RemoteFile(etag=self.etag, last_modified=LAST_MODIFIED, size=self.size)

    def download(self, url: str, dest: Path) -> None:
        self.downloads += 1
        shutil.copy(self.zip_path, dest)


class FakeLanding:
    """In-memory landing container that records the order of writes."""

    def __init__(self, files: dict[str, bytes] | None = None):
        self.files = dict(files or {})
        self.order: list[str] = []

    def write(self, path: str, data: bytes) -> None:
        self.files[path] = data
        self.order.append(path)

    def upload_file(self, path: str, local_path: Path) -> None:
        self.write(path, Path(local_path).read_bytes())

    def exists(self, path: str) -> bool:
        return path in self.files

    def list_paths(self, prefix: str) -> list[str]:
        return [p for p in self.files if p.startswith(prefix + "/")]

    def read(self, path: str) -> bytes:
        return self.files[path]


def landed_before(**fields) -> FakeLanding:
    """A lake that already holds one ISED manifest with these fields."""
    manifest = {"run_id": "20261101T000000Z-aaaaaaaa", **fields}
    return FakeLanding({"_manifests/ised/20261101T000000Z-aaaaaaaa.json": json.dumps(manifest)})


QUIET = {"log": lambda message: None}


# --- parse_extract ---------------------------------------------------------------------------


def test_parse_cleans_names_drops_contacts_and_keeps_raw_text(tmp_path):
    zip_path = make_zip(tmp_path / "x.zip", good_rows=2, bad_rows=1)
    out = tmp_path / "out.parquet"

    result = ised.parse_extract(zip_path, out, "uri", "run-1", NOW)

    table = pq.read_table(out)
    assert result.rows == 2 == table.num_rows
    expected = [n for n in EXPECTED_HEADER if n not in ised.CONTACT_COLUMNS]
    assert table.column_names == expected + ["_ingested_at", "_source_uri", "_run_id"]
    assert table["reference_number"].to_pylist() == ["", ""]  # not turned into null
    assert table["record_id"].to_pylist() == ["R0", "R1"]
    assert result.original_header[0] == "upload_date*"  # BOM gone, original name kept


def test_invalid_rows_are_quarantined_without_contact_data(tmp_path):
    zip_path = make_zip(tmp_path / "x.zip", good_rows=2, bad_rows=1)

    result = ised.parse_extract(zip_path, tmp_path / "out.parquet", "uri", "run-1", NOW)

    assert len(result.rejected) == 1
    line = result.rejected[0]
    assert "Skysurf Canada Communications Inc." in line
    assert "K1A 0B1" in line
    for value in CONTACT_VALUES.values():
        assert value not in line


def test_changed_header_fails_loudly(tmp_path):
    header = list(EXPECTED_HEADER[:-1]) + ["something_new"]
    zip_path = make_zip(tmp_path / "x.zip", header=header)

    with pytest.raises(ised.SchemaMismatchError):
        ised.parse_extract(zip_path, tmp_path / "out.parquet", "uri", "run-1", NOW)


def test_unexpected_zip_contents_fail(tmp_path):
    zip_path = make_zip(tmp_path / "x.zip", extra_member=True)

    with pytest.raises(ised.ExtractError):
        ised.parse_extract(zip_path, tmp_path / "out.parquet", "uri", "run-1", NOW)


def test_extract_date_comes_from_last_modified():
    remote = RemoteFile(etag="", last_modified="Tue, 01 Dec 2026 05:07:00 GMT", size=None)
    assert remote.extract_date == "2026-12-01"


# --- land_extract ----------------------------------------------------------------------------


def test_new_extract_lands_data_then_archive_then_manifest(tmp_path):
    zip_path = make_zip(tmp_path / "src.zip", good_rows=200, bad_rows=1)
    landing = FakeLanding()
    work = tmp_path / "work"
    work.mkdir()

    result = ised.land_extract(FakeHttp(zip_path), landing, work, run_id="run-1", **QUIET)

    assert result.status == "landed"
    assert landing.order == [
        "ised/site_data/extract_date=2026-12-01/part-0000.parquet",
        "ised/site_data_rejected/extract_date=2026-12-01/rejected.csv",
        "ised/site_data_archive/extract_date=2026-12-01/Site_Data_Extract_FX.zip",
        "_manifests/ised/run-1.json",
    ]
    manifest = json.loads(landing.files["_manifests/ised/run-1.json"])
    assert manifest["total_rows"] == 200
    assert manifest["rejected_rows"] == 1
    assert manifest["sha256"] == ised.sha256_file(zip_path)
    assert manifest["etag"] == '"v1"'
    assert manifest["last_modified"] == LAST_MODIFIED
    assert manifest["dropped_columns"] == list(ised.CONTACT_COLUMNS)


def test_unchanged_etag_downloads_nothing(tmp_path):
    http = FakeHttp(make_zip(tmp_path / "src.zip"))
    landing = landed_before(etag='"v1"', last_modified=LAST_MODIFIED)

    result = ised.land_extract(http, landing, tmp_path, **QUIET)

    assert result.status == "unchanged"
    assert http.downloads == 0
    assert landing.order == []


def test_new_etag_but_same_content_lands_nothing(tmp_path):
    zip_path = make_zip(tmp_path / "src.zip")
    http = FakeHttp(zip_path, etag='"v2"')
    landing = landed_before(
        etag='"v1"', last_modified=LAST_MODIFIED, sha256=ised.sha256_file(zip_path)
    )
    work = tmp_path / "work"
    work.mkdir()

    result = ised.land_extract(http, landing, work, **QUIET)

    assert result.status == "same_content"
    assert http.downloads == 1
    assert landing.order == []


def test_force_lands_an_unchanged_extract(tmp_path):
    http = FakeHttp(make_zip(tmp_path / "src.zip", good_rows=200))
    landing = landed_before(etag='"v1"', last_modified=LAST_MODIFIED)
    work = tmp_path / "work"
    work.mkdir()

    result = ised.land_extract(http, landing, work, force=True, run_id="run-2", **QUIET)

    assert result.status == "landed"
    assert landing.order[-1] == "_manifests/ised/run-2.json"


def test_too_many_invalid_rows_lands_nothing(tmp_path):
    http = FakeHttp(make_zip(tmp_path / "src.zip", good_rows=10, bad_rows=1))  # 9% invalid
    landing = FakeLanding()
    work = tmp_path / "work"
    work.mkdir()

    with pytest.raises(ised.TooManyRejectedError):
        ised.land_extract(http, landing, work, **QUIET)
    assert landing.order == []


def test_truncated_download_fails(tmp_path):
    zip_path = make_zip(tmp_path / "src.zip")
    http = FakeHttp(zip_path, size=zip_path.stat().st_size + 1)
    work = tmp_path / "work"
    work.mkdir()

    with pytest.raises(ised.ExtractError):
        ised.land_extract(http, FakeLanding(), work, **QUIET)

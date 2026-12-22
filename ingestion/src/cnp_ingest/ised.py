"""ISED spectrum licence site data: download the terrestrial extract and land it (ADR-0008).

One run:
  1. HEAD the ZIP; if its ETag and Last-Modified match the latest manifest, stop (no download).
  2. Download it; if its SHA-256 matches the latest manifest, stop.
  3. Stream the CSV inside the ZIP into Parquet: every column as text, contact columns never read,
     invalid CSV rows quarantined (contact fields blanked).
  4. Upload the Parquet, the rejected rows and the original ZIP, then the manifest last.
"""

import csv
import hashlib
import io
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Protocol

import pyarrow as pa
import pyarrow.csv as pv
import pyarrow.parquet as pq

from cnp_ingest.landing import Landing, latest_manifest, write_manifest
from cnp_ingest.paths import data_path, new_run_id
from cnp_ingest.writer import LandedFile, add_metadata

URL = "https://www.ic.gc.ca/engineering/SMS_TAFL_Files/Site_Data_Extract_FX.zip"
SOURCE = "ised"
DATASET = "site_data"  # what bronze reads
REJECTED_DATASET = "site_data_rejected"
ARCHIVE_DATASET = "site_data_archive"
PARTITION_COL = "extract_date"
CSV_MEMBER = "Site_Data_Extract_FX.csv"
ARCHIVE_NAME = "Site_Data_Extract_FX.zip"
REJECTED_NAME = "rejected.csv"

# Header of the 2026-12-01 extract, with the BOM and the trailing `*` removed (DATA_SOURCES §2).
EXPECTED_HEADER = (
    "upload_date",
    "licence_number",
    "reference_number",
    "subservice_id",
    "licence_category",
    "area_id",
    "area_name",
    "account_number",
    "licensee_name",
    "contact_name",
    "business_telephone",
    "email_address",
    "location",
    "station_type",
    "technology",
    "cell_id",
    "physical_id",
    "province_code",
    "latitude",
    "longitude",
    "site_type",
    "structure_height",
    "structure_type",
    "date_last_changed",
    "record_id",
    "tx_frequency",
    "rx_frequency",
    "tx_radio_model_number",
    "rx_radio_model_number",
    "tx_radio_manufacturer_code",
    "rx_radio_manufacturer_code",
    "tx_certification_no",
    "rx_certification_no",
    "bandwidth",
    "class_emission",
    "tx_power",
    "downlink_allocation",
    "tx_ant_type",
    "rx_ant_type",
    "tx_number_antennas",
    "rx_number_antennas",
    "tx_ant_model_no",
    "rx_ant_model_no",
    "tx_ant_manufacturer",
    "rx_ant_manufacturer",
    "tx_ant_height",
    "rx_ant_height",
    "tx_ant_omni_indicator",
    "rx_ant_omni_indicator",
    "tx_ant_horiz_beamwidth",
    "rx_ant_horiz_beamwidth",
    "tx_ant_vert_beamwidth",
    "rx_ant_vert_beamwidth",
    "tx_ant_azimuth",
    "rx_ant_azimuth",
    "tx_ant_elevation_angle",
    "rx_ant_elevation_angle",
    "tx_ant_gain",
    "rx_ant_gain",
    "tx_line_loss",
    "rx_line_loss",
)

# Named people's contact details: never landed in the Parquet or the quarantine file (ADR-0008).
CONTACT_COLUMNS = ("contact_name", "business_telephone", "email_address")
CONTACT_INDEXES = tuple(EXPECTED_HEADER.index(c) for c in CONTACT_COLUMNS)

# 944 of 2,202,467 rows (0.043%) were invalid in the 2026-12-01 extract. Far more than that means
# the format changed, and landing the result would look like thousands of changed sites.
MAX_REJECTED_SHARE = 0.01

BLOCK_SIZE = 32 * 2**20  # bytes of CSV per Arrow batch: keeps memory small
TIMEOUT_S = 60
USER_AGENT = "cnp-ingest/0.1"


class ExtractError(Exception):
    """The download or the ZIP isn't what we expect."""


class SchemaMismatchError(Exception):
    """The CSV header differs from EXPECTED_HEADER."""


class TooManyRejectedError(Exception):
    """More than MAX_REJECTED_SHARE of the rows aren't valid CSV."""


@dataclass(frozen=True)
class RemoteFile:
    """What a HEAD request tells us about the extract."""

    etag: str
    last_modified: str  # the raw header, e.g. "Tue, 01 Dec 2026 05:07:00 GMT"
    size: int | None

    @property
    def extract_date(self) -> str:
        """ISED's file date (UTC), used as the partition value."""
        return parsedate_to_datetime(self.last_modified).astimezone(UTC).date().isoformat()


class HttpClient(Protocol):
    """The two HTTP calls we make, so tests can pass a fake."""

    def head(self, url: str) -> RemoteFile: ...

    def download(self, url: str, dest: Path) -> None: ...


class UrllibClient:
    """Standard-library HTTP: no extra dependency. Errors (4xx/5xx, timeouts) raise."""

    def head(self, url: str) -> RemoteFile:
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            headers = response.headers
        if not headers.get("Last-Modified"):
            raise ExtractError(f"No Last-Modified header from {url}")
        length = headers.get("Content-Length")
        return RemoteFile(
            etag=headers.get("ETag", ""),
            last_modified=headers["Last-Modified"],
            size=int(length) if length else None,
        )

    def download(self, url: str, dest: Path) -> None:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response, open(dest, "wb") as f:
            while chunk := response.read(2**20):
                f.write(chunk)


@dataclass(frozen=True)
class ParseResult:
    rows: int
    rejected: list[str]  # CSV lines, contact fields blanked
    original_header: list[str]


@dataclass(frozen=True)
class IsedResult:
    status: str  # "unchanged", "same_content" or "landed"
    remote: RemoteFile
    manifest: dict | None


def sha256_file(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source_uri(extract_date: str) -> str:
    return f"{URL}?extract_date={extract_date}"


def clean_name(name: str) -> str:
    """`upload_date*` -> `upload_date`; also drops a BOM if one is left."""
    return name.lstrip("\ufeff").strip().rstrip("*")


def read_header(zf: zipfile.ZipFile, member: str) -> list[str]:
    """The header as ISED wrote it (BOM removed by utf-8-sig)."""
    with zf.open(member) as f:
        line = f.readline().decode("utf-8-sig").rstrip("\r\n")
    return next(csv.reader([line]))


def blank_contacts(line: str) -> str:
    """Re-write an invalid line with the contact fields emptied.

    The extra fields in invalid rows start at `location` (field 12), so the contact fields
    (9-11) are still in their own positions.
    """
    fields = next(csv.reader([line.rstrip("\r\n")]))
    for i in CONTACT_INDEXES:
        if i < len(fields):
            fields[i] = ""
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n").writerow(fields)
    return out.getvalue()


def parse_extract(
    zip_path: Path, parquet_path: Path, uri: str, run_id: str, ingested_at: datetime
) -> ParseResult:
    """Stream the CSV inside the ZIP into one Parquet file, batch by batch."""
    with zipfile.ZipFile(zip_path) as zf:
        members = zf.namelist()
        if members != [CSV_MEMBER]:
            raise ExtractError(f"Expected only {CSV_MEMBER} in the ZIP, found {members}")

        original = read_header(zf, CSV_MEMBER)
        names = [clean_name(n) for n in original]
        if tuple(names) != EXPECTED_HEADER:
            raise SchemaMismatchError(f"Expected header {EXPECTED_HEADER}, got {tuple(names)}")

        invalid: list[str] = []

        def keep_invalid(row) -> str:
            invalid.append(row.text)
            return "skip"

        rows = 0
        writer = None
        with zf.open(CSV_MEMBER) as f:
            reader = pv.open_csv(
                f,
                read_options=pv.ReadOptions(column_names=names, skip_rows=1, block_size=BLOCK_SIZE),
                parse_options=pv.ParseOptions(invalid_row_handler=keep_invalid),
                convert_options=pv.ConvertOptions(
                    column_types={n: pa.string() for n in names},
                    include_columns=[n for n in names if n not in CONTACT_COLUMNS],
                    strings_can_be_null=False,  # "" stays "", exactly as ISED wrote it
                ),
            )
            try:
                for batch in reader:
                    table = add_metadata(pa.Table.from_batches([batch]), uri, run_id, ingested_at)
                    if writer is None:
                        writer = pq.ParquetWriter(parquet_path, table.schema)
                    writer.write_table(table)
                    rows += table.num_rows
            finally:
                if writer is not None:
                    writer.close()

    if rows == 0:
        raise ExtractError("The extract has no valid rows")
    return ParseResult(rows, [blank_contacts(line) for line in invalid], original)


def is_unchanged(latest: dict | None, remote: RemoteFile) -> bool:
    """Same ETag and Last-Modified as the last landed extract."""
    return (
        latest is not None
        and bool(remote.etag)
        and latest.get("etag") == remote.etag
        and latest.get("last_modified") == remote.last_modified
    )


def land_extract(
    http: HttpClient,
    landing: Landing,
    workdir: Path,
    force: bool = False,
    run_id: str | None = None,
    log: Callable[[str], None] = print,
) -> IsedResult:
    """Land the current ISED extract if it changed (or if `force`). `workdir` is a temp folder."""
    remote = http.head(URL)
    latest = latest_manifest(landing, SOURCE)
    if not force and is_unchanged(latest, remote):
        return IsedResult("unchanged", remote, latest)

    zip_path = workdir / ARCHIVE_NAME
    size_text = f"{remote.size:,}" if remote.size is not None else "unknown"
    log(f"Downloading {URL} ({size_text} bytes)")
    http.download(URL, zip_path)
    zip_bytes = zip_path.stat().st_size
    if remote.size is not None and zip_bytes != remote.size:
        raise ExtractError(f"Downloaded {zip_bytes:,} bytes, server said {remote.size:,}")
    sha256 = sha256_file(zip_path)
    if not force and latest is not None and latest.get("sha256") == sha256:
        return IsedResult("same_content", remote, latest)

    run_id = run_id or new_run_id()
    started_at = datetime.now(UTC)
    day = remote.extract_date
    uri = source_uri(day)
    parquet_local = workdir / "part-0000.parquet"
    log(f"Parsing {CSV_MEMBER} (extract {day})")
    parsed = parse_extract(zip_path, parquet_local, uri, run_id, started_at)

    n_rejected = len(parsed.rejected)
    share = n_rejected / (parsed.rows + n_rejected)
    if share > MAX_REJECTED_SHARE:
        raise TooManyRejectedError(
            f"{n_rejected:,} of {parsed.rows + n_rejected:,} rows invalid ({share:.2%}); "
            f"limit {MAX_REJECTED_SHARE:.0%}. Nothing was landed."
        )

    # Data first ...
    parquet_path = data_path(SOURCE, DATASET, PARTITION_COL, day)
    landing.upload_file(parquet_path, parquet_local)
    rejected_path = None
    if parsed.rejected:
        rejected_path = data_path(SOURCE, REJECTED_DATASET, PARTITION_COL, day, REJECTED_NAME)
        landing.write(rejected_path, "".join(parsed.rejected).encode("utf-8"))
    archive_path = data_path(SOURCE, ARCHIVE_DATASET, PARTITION_COL, day, ARCHIVE_NAME)
    landing.upload_file(archive_path, zip_path)

    # ... manifest last.
    manifest = write_manifest(
        landing,
        SOURCE,
        run_id,
        uri,
        [LandedFile(parquet_path, day, parsed.rows)],
        started_at,
        extra={
            "etag": remote.etag,
            "last_modified": remote.last_modified,
            "sha256": sha256,
            "zip_bytes": zip_bytes,
            "csv_member": CSV_MEMBER,
            "original_header": parsed.original_header,
            "dropped_columns": list(CONTACT_COLUMNS),
            "rejected_rows": n_rejected,
            "rejected_path": rejected_path,
            "archive_path": archive_path,
        },
    )
    return IsedResult("landed", remote, manifest)

"""Statistics Canada 2021 census geography: land the CSD boundaries and population estimates.

StatCan's pages don't allow scripted downloads, so both ZIPs are downloaded by hand and uploaded
from a local device. Each file is landed as published (ADR-0003):
  - boundaries: the shapefile inside the ZIP becomes Parquet. The geometry stays WKB in
    EPSG:3347, invalid shapes included (silver runs make_valid). Only names change: lowercase,
    and the geometry column is called `geometry`.
  - population: table 17-10-0155-01, every row, year and column, all as text. "" stays "".

One run per file:
  1. SHA-256 of the ZIP; skip if an earlier manifest landed the same bytes for this dataset.
  2. Read and check it. If any check fails, nothing is uploaded.
  3. Upload the Parquet and the original ZIP, then the manifest last.

Only the file's name is recorded, never its local path (which can hold a user name).
"""

import csv
import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pv
import pyarrow.parquet as pq

from cnp_ingest.ised import sha256_file
from cnp_ingest.landing import Landing, write_manifest
from cnp_ingest.paths import data_path, manifest_dir, new_run_id
from cnp_ingest.writer import LandedFile, add_metadata

SOURCE = "statcan"
ORIGIN = "Downloaded by hand from Statistics Canada; uploaded from a local device"
URI_PREFIX = "local-upload:"

# Boundary file lcsd000b21a_e: Lambert, CSD, Canada, cartographic, 2021, shapefile, English.
BOUNDARY_LAYER = "lcsd000b21a_e"
BOUNDARY_MEMBERS = frozenset(f"{BOUNDARY_LAYER}.{ext}" for ext in ("shp", "shx", "dbf", "prj"))
BOUNDARY_FIELDS = ("CSDUID", "DGUID", "CSDNAME", "CSDTYPE", "LANDAREA", "PRUID")
BOUNDARY_CRS = "EPSG:3347"  # NAD83 / Statistics Canada Lambert, metres
GEOMETRY_COLUMN = "geometry"
CENSUS_YEAR = "2021"

# Table 17-10-0155-01, "Population estimates, July 1, by census subdivision, 2021 boundaries".
POPULATION_MEMBER = "17100155.csv"
POPULATION_HEADER = (
    "ref_date",
    "geo",
    "dguid",
    "uom",
    "uom_id",
    "scalar_factor",
    "scalar_id",
    "vector",
    "coordinate",
    "value",
    "status",
    "symbol",
    "terminated",
    "decimals",
)


class StatcanFileError(Exception):
    """The ZIP isn't the file we expect, or its key isn't unique."""


class SchemaMismatchError(Exception):
    """Columns or CRS differ from what we pinned."""


@dataclass(frozen=True)
class Dataset:
    name: str  # what bronze reads; the archive goes to `<name>_archive`
    partition_col: str
    archive_name: str  # fixed name for the archived ZIP, whatever the local file was called


BOUNDARIES = Dataset("csd_boundaries", "census_year", f"{BOUNDARY_LAYER}.zip")
# One partition per release, named by its latest year: StatCan revises earlier years in each
# release (2025 is preliminary in the 2025 release), so staging reads the newest partition.
POPULATION = Dataset("csd_population", "ref_end_year", "17100155-eng.zip")


@dataclass(frozen=True)
class Parsed:
    table: pa.Table
    partition_value: str
    original_columns: list[str]
    details: dict[str, Any] = field(default_factory=dict)  # extra manifest fields


@dataclass(frozen=True)
class StatcanResult:
    status: str  # "unchanged" or "landed"
    dataset: str
    sha256: str
    manifest: dict | None


def source_uri(zip_path: Path) -> str:
    return f"{URI_PREFIX}{Path(zip_path).name}"


def read_boundaries(zip_path: Path) -> Parsed:
    """The CSD shapefile as an Arrow table: attributes as typed in the shapefile, WKB geometry."""
    try:
        import pyogrio
    except ImportError as e:  # optional: only this CLI command needs GDAL
        raise ImportError(
            "Landing boundaries needs the geo extra: pip install -e 'ingestion[geo]'"
        ) from e

    with zipfile.ZipFile(zip_path) as zf:
        missing = BOUNDARY_MEMBERS - set(zf.namelist())
    if missing:
        raise StatcanFileError(f"Not the {BOUNDARY_LAYER} boundary ZIP: missing {sorted(missing)}")

    # GDAL reads the shapefile straight from inside the ZIP.
    path = f"/vsizip/{Path(zip_path).resolve().as_posix()}/{BOUNDARY_LAYER}.shp"
    meta, table = pyogrio.read_arrow(path)
    if meta["crs"] != BOUNDARY_CRS:
        raise SchemaMismatchError(f"Expected CRS {BOUNDARY_CRS}, got {meta['crs']}")

    geometry_name = meta["geometry_name"] or "wkb_geometry"
    fields = tuple(n for n in table.column_names if n != geometry_name)
    if fields != BOUNDARY_FIELDS:
        raise SchemaMismatchError(f"Expected fields {BOUNDARY_FIELDS}, got {fields}")
    if table.num_rows == 0:
        raise StatcanFileError("The boundary file has no rows")
    ids = table["CSDUID"]
    if ids.null_count or pc.count_distinct(ids).as_py() != table.num_rows:
        raise StatcanFileError("CSDUID is not a unique, non-null key")

    original = list(table.column_names)
    table = table.rename_columns(
        [GEOMETRY_COLUMN if n == geometry_name else n.lower() for n in original]
    )
    return Parsed(table, CENSUS_YEAR, original, {"crs": meta["crs"], "layer": BOUNDARY_LAYER})


def read_population(zip_path: Path) -> Parsed:
    """Every row of table 17-10-0155-01, every column as text."""
    with zipfile.ZipFile(zip_path) as zf:
        if POPULATION_MEMBER not in zf.namelist():
            raise StatcanFileError(f"Not the 17-10-0155-01 ZIP: no {POPULATION_MEMBER}")
        with zf.open(POPULATION_MEMBER) as f:
            original = next(csv.reader([f.readline().decode("utf-8-sig").rstrip("\r\n")]))
        names = [n.strip().lower() for n in original]
        if tuple(names) != POPULATION_HEADER:
            raise SchemaMismatchError(f"Expected header {POPULATION_HEADER}, got {tuple(names)}")
        with zf.open(POPULATION_MEMBER) as f:
            table = pv.read_csv(  # 16.7 MB: small enough to read whole; a bad row raises
                f,
                read_options=pv.ReadOptions(column_names=names, skip_rows=1),
                convert_options=pv.ConvertOptions(
                    column_types={n: pa.string() for n in names},
                    strings_can_be_null=False,  # "" stays "", as StatCan wrote it
                ),
            )

    if table.num_rows == 0:
        raise StatcanFileError("The population table has no rows")
    years = table["ref_date"]
    if not pc.all(pc.match_substring_regex(years, r"^\d{4}$")).as_py():
        raise StatcanFileError("Expected every REF_DATE to be a year such as 2025")
    first, latest = pc.min(years).as_py(), pc.max(years).as_py()
    return Parsed(table, latest, original, {"csv_member": POPULATION_MEMBER, "ref_date_min": first})


def parse(dataset: Dataset, zip_path: Path) -> Parsed:
    if dataset == BOUNDARIES:
        return read_boundaries(zip_path)
    if dataset == POPULATION:
        return read_population(zip_path)
    raise ValueError(f"Unknown dataset {dataset.name}")


def landed_sha256s(landing: Landing, dataset: Dataset) -> set[str]:
    """SHA-256 of every ZIP already landed for this dataset. StatCan has only a few manifests."""
    hashes = set()
    for path in landing.list_paths(manifest_dir(SOURCE)):
        if path.endswith(".json"):
            manifest = json.loads(landing.read(path))
            if manifest.get("dataset") == dataset.name and manifest.get("sha256"):
                hashes.add(manifest["sha256"])
    return hashes


def land_file(
    landing: Landing,
    dataset: Dataset,
    zip_path: Path,
    workdir: Path,
    force: bool = False,
    run_id: str | None = None,
    log: Callable[[str], None] = print,
) -> StatcanResult:
    """Land one downloaded ZIP unless the same bytes were landed before (or if `force`)."""
    zip_path = Path(zip_path)
    sha256 = sha256_file(zip_path)
    if not force and sha256 in landed_sha256s(landing, dataset):
        return StatcanResult("unchanged", dataset.name, sha256, None)

    log(f"Reading {zip_path.name}")
    parsed = parse(dataset, zip_path)  # every check runs before anything is uploaded

    run_id = run_id or new_run_id()
    started_at = datetime.now(UTC)
    uri = source_uri(zip_path)
    table = add_metadata(parsed.table, uri, run_id, started_at)
    parquet_local = workdir / f"{dataset.name}.parquet"
    pq.write_table(table, parquet_local)

    # Data first ...
    value = parsed.partition_value
    parquet_path = data_path(SOURCE, dataset.name, dataset.partition_col, value)
    log(f"Uploading {table.num_rows:,} rows to {parquet_path}")
    landing.upload_file(parquet_path, parquet_local)
    archive_path = data_path(
        SOURCE, f"{dataset.name}_archive", dataset.partition_col, value, dataset.archive_name
    )
    landing.upload_file(archive_path, zip_path)

    # ... manifest last.
    stat = zip_path.stat()
    manifest = write_manifest(
        landing,
        SOURCE,
        run_id,
        uri,
        [LandedFile(parquet_path, value, table.num_rows)],
        started_at,
        extra={
            "dataset": dataset.name,
            "origin": ORIGIN,
            "original_file_name": zip_path.name,
            "sha256": sha256,
            "zip_bytes": stat.st_size,
            "file_modified_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
            "original_columns": parsed.original_columns,
            "archive_path": archive_path,
            **parsed.details,
        },
    )
    return StatcanResult("landed", dataset.name, sha256, manifest)

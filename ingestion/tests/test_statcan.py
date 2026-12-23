"""StatCan extractor tests. The fixtures copy what probing found in the real files:
- population: a UTF-8 BOM, quoted fields, aggregate rows, `..` with an empty VALUE, real zeros;
- boundaries: the six fields of lcsd000b21a_e in EPSG:3347, an accented name, WKB polygons.
Boundary tests need the `geo` extra (pyogrio) and are skipped without it."""

import json
import struct
import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cnp_ingest import statcan
from cnp_ingest.statcan import (
    BOUNDARIES,
    BOUNDARY_FIELDS,
    POPULATION,
    SchemaMismatchError,
    StatcanFileError,
)

QUIET = {"log": lambda message: None}
HEADER = [
    "REF_DATE", "GEO", "DGUID", "UOM", "UOM_ID", "SCALAR_FACTOR", "SCALAR_ID",
    "VECTOR", "COORDINATE", "VALUE", "STATUS", "SYMBOL", "TERMINATED", "DECIMALS",
]  # fmt: skip


def pop_row(year: str, geo: str, dguid: str, value: str, status: str = "") -> list[str]:
    return [year, geo, dguid, "Persons", "249", "units", "0", "v1", "1", value, status, "", "", "0"]


def make_population_zip(
    path: Path, header: list[str] | None = None, years: tuple[str, ...] = ("2024", "2025")
) -> Path:
    rows = []
    for year in years:
        rows += [
            pop_row(year, "Canada", "2021A00001124", "41000000"),  # aggregate row
            pop_row(year, "Lévis (V), Quebec", "2021A00052425213", "150000"),
            pop_row(year, "Region 1, Unorganized", "2021A00056101063", "", ".."),
            pop_row(year, "Tiny reserve", "2021A00054700001", "0"),  # a real zero
        ]
    lines = [header or HEADER, *rows]
    text = "\n".join(",".join(f'"{v}"' for v in line) for line in lines) + "\n"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(statcan.POPULATION_MEMBER, text.encode("utf-8-sig"))  # BOM, like StatCan
        zf.writestr("17100155_MetaData.csv", "metadata")
    return path


def square_wkb(x: float, y: float, size: float = 1000.0) -> bytes:
    """A little-endian WKB polygon (type 3) with one closed ring of five points.

    Clockwise, as shapefiles store outer rings: GDAL would reverse a counter-clockwise ring on
    write, and the round trip would no longer return the same bytes.
    """
    ring = [(x, y), (x, y + size), (x + size, y + size), (x + size, y), (x, y)]
    return struct.pack("<BIII", 1, 3, 1, len(ring)) + b"".join(struct.pack("<dd", *p) for p in ring)


BOUNDARY_ROWS = [
    ("2425213", "Lévis", "V", 449.3, "24", square_wkb(7_600_000, 1_200_000)),
    ("3520005", "Toronto", "C", 631.1, "35", square_wkb(7_200_000, 900_000)),
    ("6101063", "Region 1, Unorganized", "NO", 0.0034, "61", square_wkb(5_000_000, 2_500_000)),
]


@pytest.fixture
def pyogrio():
    return pytest.importorskip("pyogrio")


def make_boundaries_zip(
    pyogrio,
    folder: Path,
    rows=BOUNDARY_ROWS,
    crs: str = "EPSG:3347",
    extra_field: bool = False,
    skip_member: str | None = None,
) -> Path:
    shp_dir = folder / "shp"
    shp_dir.mkdir()
    columns = {
        "CSDUID": [r[0] for r in rows],
        "DGUID": [f"2021A0005{r[0]}" for r in rows],
        "CSDNAME": [r[1] for r in rows],
        "CSDTYPE": [r[2] for r in rows],
        "LANDAREA": pa.array([r[3] for r in rows], pa.float64()),
        "PRUID": [r[4] for r in rows],
    }
    if extra_field:
        columns["EXTRA"] = ["x"] * len(rows)
    columns["geometry"] = pa.array([r[5] for r in rows], pa.binary())
    pyogrio.write_arrow(
        pa.table(columns),
        shp_dir / f"{statcan.BOUNDARY_LAYER}.shp",
        driver="ESRI Shapefile",
        geometry_name="geometry",
        geometry_type="Polygon",
        crs=crs,
        encoding="UTF-8",
    )
    path = folder / "CSD_map.zip"  # the name a download might have
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(shp_dir.iterdir()):
            if f.name != skip_member:
                zf.write(f, f.name)
    return path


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


def manifests(landing: FakeLanding) -> list[dict]:
    return [json.loads(v) for k, v in landing.files.items() if k.startswith("_manifests/")]


def workdir(tmp_path: Path) -> Path:
    path = tmp_path / "work"
    path.mkdir(exist_ok=True)
    return path


# --- population ------------------------------------------------------------------------------


def test_population_keeps_every_row_and_year_as_text(tmp_path):
    parsed = statcan.read_population(make_population_zip(tmp_path / "pop.zip"))
    assert parsed.table.num_rows == 8  # aggregates included
    assert parsed.table.column_names == list(statcan.POPULATION_HEADER)
    assert all(t == pa.string() for t in parsed.table.schema.types)
    assert parsed.original_columns == HEADER  # BOM gone, case as published
    rows = parsed.table.to_pylist()
    region = next(r for r in rows if r["geo"].startswith("Region 1"))
    assert (region["value"], region["status"]) == ("", "..")  # empty stays "", never NULL or 0
    assert any(r["value"] == "0" for r in rows)
    assert any(r["geo"].startswith("Lévis") for r in rows)


def test_population_partition_is_the_latest_year(tmp_path):
    parsed = statcan.read_population(
        make_population_zip(tmp_path / "pop.zip", years=("2001", "2025", "2019"))
    )
    assert parsed.partition_value == "2025"
    assert parsed.details["ref_date_min"] == "2001"


def test_population_header_change_fails(tmp_path):
    header = HEADER[:-1] + ["NEW_COLUMN"]
    with pytest.raises(SchemaMismatchError):
        statcan.read_population(make_population_zip(tmp_path / "pop.zip", header=header))


def test_population_ref_date_that_is_not_a_year_fails(tmp_path):
    with pytest.raises(StatcanFileError, match="year"):
        statcan.read_population(make_population_zip(tmp_path / "pop.zip", years=("2025-07",)))


def test_population_zip_without_the_table_fails(tmp_path):
    path = tmp_path / "other.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("something.csv", "a,b\n")
    with pytest.raises(StatcanFileError):
        statcan.read_population(path)


# --- land_file -------------------------------------------------------------------------------


def test_land_population_writes_data_then_archive_then_manifest(tmp_path):
    zip_path = make_population_zip(tmp_path / "17100155-eng.zip")
    landing = FakeLanding()
    result = statcan.land_file(landing, POPULATION, zip_path, workdir(tmp_path), **QUIET)

    assert result.status == "landed"
    assert landing.order == [
        "statcan/csd_population/ref_end_year=2025/part-0000.parquet",
        "statcan/csd_population_archive/ref_end_year=2025/17100155-eng.zip",
        f"_manifests/statcan/{result.manifest['run_id']}.json",
    ]
    assert landing.files[landing.order[1]] == zip_path.read_bytes()

    table = pq.read_table(pa.BufferReader(landing.files[landing.order[0]]))
    assert table.num_rows == 8
    assert set(table["_source_uri"].to_pylist()) == {"local-upload:17100155-eng.zip"}

    m = result.manifest
    assert m["dataset"] == "csd_population"
    assert m["sha256"] == result.sha256
    assert m["original_file_name"] == "17100155-eng.zip"
    assert m["origin"].startswith("Downloaded by hand")
    assert m["total_rows"] == 8


def test_manifest_never_holds_the_local_path(tmp_path):
    zip_path = make_population_zip(tmp_path / "17100155-eng.zip")
    landing = FakeLanding()
    statcan.land_file(landing, POPULATION, zip_path, workdir(tmp_path), **QUIET)
    text = json.dumps(manifests(landing))
    assert str(tmp_path) not in text
    assert tmp_path.as_posix() not in text


def test_same_file_twice_is_skipped_and_force_lands_again(tmp_path):
    zip_path = make_population_zip(tmp_path / "17100155-eng.zip")
    landing = FakeLanding()
    statcan.land_file(landing, POPULATION, zip_path, workdir(tmp_path), **QUIET)
    writes = len(landing.order)

    again = statcan.land_file(landing, POPULATION, zip_path, workdir(tmp_path), **QUIET)
    assert again.status == "unchanged"
    assert len(landing.order) == writes

    forced = statcan.land_file(
        landing, POPULATION, zip_path, workdir(tmp_path), force=True, **QUIET
    )
    assert forced.status == "landed"
    assert len(manifests(landing)) == 2


def test_a_hash_landed_for_another_dataset_does_not_count(tmp_path):
    zip_path = make_population_zip(tmp_path / "17100155-eng.zip")
    landing = FakeLanding()
    statcan.land_file(landing, POPULATION, zip_path, workdir(tmp_path), **QUIET)
    assert statcan.landed_sha256s(landing, POPULATION)
    assert statcan.landed_sha256s(landing, BOUNDARIES) == set()


def test_a_failed_check_lands_nothing(tmp_path):
    zip_path = make_population_zip(tmp_path / "pop.zip", header=HEADER[:-1] + ["X"])
    landing = FakeLanding()
    with pytest.raises(SchemaMismatchError):
        statcan.land_file(landing, POPULATION, zip_path, workdir(tmp_path), **QUIET)
    assert landing.files == {}


# --- boundaries (need the geo extra) ---------------------------------------------------------


def test_boundaries_keep_attributes_and_geometry_as_published(pyogrio, tmp_path):
    parsed = statcan.read_boundaries(make_boundaries_zip(pyogrio, tmp_path))
    t = parsed.table
    assert t.column_names == [f.lower() for f in BOUNDARY_FIELDS] + ["geometry"]
    assert parsed.original_columns[: len(BOUNDARY_FIELDS)] == list(BOUNDARY_FIELDS)
    assert parsed.partition_value == "2021"
    assert parsed.details["crs"] == "EPSG:3347"
    assert t["csdname"].to_pylist()[0] == "Lévis"  # UTF-8 survives
    assert t["landarea"].type == pa.float64()
    assert t["geometry"].to_pylist() == [r[5] for r in BOUNDARY_ROWS]  # same WKB bytes


def test_boundaries_in_another_crs_fail(pyogrio, tmp_path):
    with pytest.raises(SchemaMismatchError, match="CRS"):
        statcan.read_boundaries(make_boundaries_zip(pyogrio, tmp_path, crs="EPSG:4326"))


def test_boundaries_with_an_extra_field_fail(pyogrio, tmp_path):
    with pytest.raises(SchemaMismatchError, match="fields"):
        statcan.read_boundaries(make_boundaries_zip(pyogrio, tmp_path, extra_field=True))


def test_boundaries_with_a_duplicate_csduid_fail(pyogrio, tmp_path):
    rows = [*BOUNDARY_ROWS, BOUNDARY_ROWS[0]]
    with pytest.raises(StatcanFileError, match="CSDUID"):
        statcan.read_boundaries(make_boundaries_zip(pyogrio, tmp_path, rows=rows))


def test_boundary_zip_missing_a_member_fails(pyogrio, tmp_path):
    zip_path = make_boundaries_zip(pyogrio, tmp_path, skip_member="lcsd000b21a_e.dbf")
    with pytest.raises(StatcanFileError, match="dbf"):
        statcan.read_boundaries(zip_path)


def test_land_boundaries_end_to_end(pyogrio, tmp_path):
    zip_path = make_boundaries_zip(pyogrio, tmp_path)
    landing = FakeLanding()
    result = statcan.land_file(landing, BOUNDARIES, zip_path, workdir(tmp_path), **QUIET)

    assert landing.order[:2] == [
        "statcan/csd_boundaries/census_year=2021/part-0000.parquet",
        "statcan/csd_boundaries_archive/census_year=2021/lcsd000b21a_e.zip",
    ]
    table = pq.read_table(pa.BufferReader(landing.files[landing.order[0]]))
    assert table.num_rows == 3
    assert table["geometry"].to_pylist() == [r[5] for r in BOUNDARY_ROWS]
    m = result.manifest
    assert (m["dataset"], m["crs"], m["original_file_name"]) == (
        "csd_boundaries",
        "EPSG:3347",
        "CSD_map.zip",
    )

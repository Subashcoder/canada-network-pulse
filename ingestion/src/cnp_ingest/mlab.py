"""M-Lab NDT7 extractor: one day of Canadian tests, from BigQuery to the landing container.

Queries run as the `measurement-lab` project, so M-Lab pays (ADR-0002).
"""

from datetime import date
from importlib import resources
from typing import Any, Protocol

import pyarrow as pa
from google.cloud import bigquery

from cnp_ingest.landing import Landing, land_tables

BILLING_PROJECT = "measurement-lab"
SOURCE = "mlab"
DATASET = "ndt7"
PARTITION_COL = "test_date"
SQL_FILE = "mlab_ndt7_canada.sql"

# The query scans ~3.2 GB per day (dry run, 2026-12-01). BigQuery refuses any query that would
# scan more than this cap, so a query that loses its date filter fails instead of scanning TBs.
MAX_BYTES_BILLED = 10 * 10**9

# Columns the SQL must return, in order. Anything else fails loudly (upstream schema change).
EXPECTED_COLUMNS = (
    "id",
    "date",
    "direction",
    "has_both_directions",
    "test_time",
    "mean_throughput_mbps",
    "min_rtt_ms",
    "loss_rate",
    "client_asn",
    "client_as_name",
    "client_province_code",
    "client_city",
    "client_latitude",
    "client_longitude",
    "server_site",
    "server_country_code",
    "test_duration_ms",
    "final_snapshot_bytes",
    "is_early_exit",
    "is_oam",
    "is_rfc1918",
    "is_production",
)


class SchemaMismatchError(Exception):
    """The query returned different columns than expected."""


class EmptyDayError(Exception):
    """The query returned no rows for the day (often: M-Lab hasn't published it yet)."""


class QueryClient(Protocol):
    """The part of bigquery.Client we use, so tests can pass a fake."""

    def query(self, query: str, job_config: bigquery.QueryJobConfig) -> Any: ...


def make_client() -> bigquery.Client:
    """BigQuery client billed to M-Lab. Credentials come from `gcloud auth application-default`."""
    return bigquery.Client(project=BILLING_PROJECT)


def load_query() -> str:
    """The extractor SQL, shipped inside the package."""
    return (resources.files("cnp_ingest") / "sql" / SQL_FILE).read_text(encoding="utf-8")


def job_config(run_date: date) -> bigquery.QueryJobConfig:
    """Date as a query parameter (never pasted into the SQL), plus the cost cap."""
    return bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("run_date", "DATE", run_date)],
        maximum_bytes_billed=MAX_BYTES_BILLED,
    )


def source_uri(run_date: date) -> str:
    return f"bigquery://{BILLING_PROJECT}.ndt.ndt7?date={run_date.isoformat()}"


def check_schema(table: pa.Table) -> None:
    actual = tuple(table.column_names)
    if actual != EXPECTED_COLUMNS:
        raise SchemaMismatchError(f"Expected columns {EXPECTED_COLUMNS}, got {actual}")


def fetch_day(client: QueryClient, run_date: date) -> pa.Table:
    """Run the query for one day and return the rows as an Arrow table."""
    job = client.query(load_query(), job_config=job_config(run_date))
    # The faster BigQuery Storage API needs a permission on M-Lab's project we may not have;
    # the plain REST download is fine for ~200k rows.
    table = job.to_arrow(create_bqstorage_client=False)
    check_schema(table)
    return table


def land_day(
    client: QueryClient, landing: Landing, run_date: date, run_id: str | None = None
) -> dict:
    """Fetch one day and land it at mlab/ndt7/test_date=<day>/, manifest last."""
    table = fetch_day(client, run_date)
    if table.num_rows == 0:
        raise EmptyDayError(f"No M-Lab rows for {run_date}; it may not be published yet.")
    return land_tables(
        landing,
        SOURCE,
        DATASET,
        PARTITION_COL,
        source_uri(run_date),
        {run_date.isoformat(): table},
        run_id=run_id,
    )

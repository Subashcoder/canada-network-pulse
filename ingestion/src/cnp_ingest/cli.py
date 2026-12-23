"""Command line for local backfills and one-off runs.

    python -m cnp_ingest.cli mlab --start 2025-12-01 --end 2026-11-30 --skip-existing
    python -m cnp_ingest.cli mlab --start 2025-12-01 --end 2026-11-30 --dry-run
    python -m cnp_ingest.cli ised --dry-run
    python -m cnp_ingest.cli ised
    python -m cnp_ingest.cli statcan --boundaries <boundary ZIP> --population <table ZIP> --dry-run

The lake account comes from --account or the CNP_LAKE_ACCOUNT environment variable.
"""

import argparse
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from cnp_ingest import ised, mlab, statcan
from cnp_ingest.landing import AdlsLanding, Landing, latest_manifest
from cnp_ingest.mlab import EmptyDayError, QueryClient
from cnp_ingest.paths import data_path

# Measured with a dry run on 2026-12-01 (ADR-0002); used only for the estimate printed up front.
MLAB_GB_PER_DAY = 3.2


@dataclass
class BackfillResult:
    landed: list[date] = field(default_factory=list)
    skipped: list[date] = field(default_factory=list)
    empty: list[date] = field(default_factory=list)


def days(start: date, end: date) -> Iterator[date]:
    """Every day from start to end, both included."""
    if end < start:
        raise ValueError(f"--end ({end}) is before --start ({start})")
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def mlab_day_path(day: date) -> str:
    return data_path(mlab.SOURCE, mlab.DATASET, mlab.PARTITION_COL, day.isoformat())


def backfill_mlab(
    client: QueryClient,
    landing: Landing,
    start: date,
    end: date,
    skip_existing: bool = False,
    log: Callable[[str], None] = print,
) -> BackfillResult:
    """Land one day at a time. Empty days are skipped; any other error stops the run."""
    result = BackfillResult()
    for day in days(start, end):
        if skip_existing and landing.exists(mlab_day_path(day)):
            log(f"{day}  skipped (already landed)")
            result.skipped.append(day)
            continue
        began = time.monotonic()
        try:
            manifest = mlab.land_day(client, landing, day)
        except EmptyDayError:
            log(f"{day}  WARNING: no rows, skipped")
            result.empty.append(day)
            continue
        log(f"{day}  {manifest['total_rows']:>8,} rows  {time.monotonic() - began:5.0f} s")
        result.landed.append(day)
    return result


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cnp_ingest.cli")
    sources = parser.add_subparsers(dest="source", required=True)
    m = sources.add_parser("mlab", help="M-Lab NDT7, one BigQuery query per day")
    m.add_argument("--start", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    m.add_argument("--end", type=date.fromisoformat, required=True, help="YYYY-MM-DD, included")
    m.add_argument("--account", default=os.environ.get("CNP_LAKE_ACCOUNT"), help="ADLS account")
    m.add_argument("--skip-existing", action="store_true", help="skip days already landed")
    m.add_argument("--dry-run", action="store_true", help="print the plan; query nothing")

    i = sources.add_parser("ised", help="ISED site data extract, landed only when it changed")
    i.add_argument("--account", default=os.environ.get("CNP_LAKE_ACCOUNT"), help="ADLS account")
    i.add_argument("--force", action="store_true", help="land even if unchanged (replay)")
    i.add_argument(
        "--dry-run",
        action="store_true",
        help="HEAD the file and compare with the last manifest; download and write nothing",
    )

    s = sources.add_parser("statcan", help="StatCan CSD boundaries and population (local files)")
    s.add_argument("--boundaries", type=Path, help="boundary ZIP holding lcsd000b21a_e.shp")
    s.add_argument("--population", type=Path, help="table 17-10-0155-01 ZIP (17100155-eng.zip)")
    s.add_argument("--account", default=os.environ.get("CNP_LAKE_ACCOUNT"), help="ADLS account")
    s.add_argument("--force", action="store_true", help="land even if already landed (replay)")
    s.add_argument(
        "--dry-run",
        action="store_true",
        help="hash the files and compare with earlier manifests; write nothing",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.source == "ised":
        return run_ised(args)
    if args.source == "statcan":
        return run_statcan(args)
    return run_mlab(args)


def run_ised(args: argparse.Namespace) -> int:
    if not args.account:
        print("No lake account: pass --account or set CNP_LAKE_ACCOUNT.", file=sys.stderr)
        return 2
    landing = AdlsLanding(args.account)
    http = ised.UrllibClient()

    if args.dry_run:
        remote = http.head(ised.URL)
        latest = latest_manifest(landing, ised.SOURCE)
        size = f"{remote.size:,}" if remote.size is not None else "unknown"
        print(f"ISED extract {remote.extract_date}: {size} bytes, ETag {remote.etag or '(none)'}")
        if ised.is_unchanged(latest, remote):
            print("Unchanged since the last landing: a run would download nothing.")
        else:
            print("Changed or never landed: a run would download and land it.")
        return 0

    with tempfile.TemporaryDirectory(prefix="cnp-ised-") as tmp:
        result = ised.land_extract(http, landing, Path(tmp), force=args.force)

    if result.status == "landed":
        m = result.manifest
        print(
            f"Landed extract {result.remote.extract_date}: {m['total_rows']:,} rows, "
            f"{m['rejected_rows']:,} rejected, run {m['run_id']}"
        )
    elif result.status == "same_content":
        print("Downloaded, but the content is identical to the last landing (same SHA-256).")
    else:
        print(f"Unchanged since the last landing (extract {result.remote.extract_date}).")
    return 0


def run_statcan(args: argparse.Namespace) -> int:
    jobs = [
        (dataset, path)
        for dataset, path in (
            (statcan.BOUNDARIES, args.boundaries),
            (statcan.POPULATION, args.population),
        )
        if path is not None
    ]
    if not jobs:
        print("Nothing to land: pass --boundaries and/or --population.", file=sys.stderr)
        return 2
    for _, path in jobs:
        if not path.is_file():
            print(f"No such file: {path}", file=sys.stderr)
            return 2
    if not args.account:
        print("No lake account: pass --account or set CNP_LAKE_ACCOUNT.", file=sys.stderr)
        return 2
    landing = AdlsLanding(args.account)

    if args.dry_run:
        for dataset, path in jobs:
            sha = ised.sha256_file(path)
            if sha in statcan.landed_sha256s(landing, dataset):
                verdict = "already landed: a run would skip it."
            else:
                verdict = "not landed yet: a run would land it."
            print(f"{dataset.name}: {path.name} (SHA-256 {sha[:12]}...) {verdict}")
        return 0

    with tempfile.TemporaryDirectory(prefix="cnp-statcan-") as tmp:
        for dataset, path in jobs:
            result = statcan.land_file(landing, dataset, path, Path(tmp), force=args.force)
            if result.status == "landed":
                m = result.manifest
                print(
                    f"Landed {dataset.name}: {m['total_rows']:,} rows to "
                    f"{m['files'][0]['path']}, run {m['run_id']}"
                )
            else:
                print(f"{dataset.name}: {path.name} was landed before (same SHA-256); skipped.")
    return 0


def run_mlab(args: argparse.Namespace) -> int:
    n_days = len(list(days(args.start, args.end)))
    print(
        f"M-Lab {args.start} -> {args.end}: {n_days} days, "
        f"~{n_days * MLAB_GB_PER_DAY:,.0f} GB scanned on M-Lab's bill (fewer with --skip-existing)"
    )
    if args.dry_run:
        return 0
    if not args.account:
        print("No lake account: pass --account or set CNP_LAKE_ACCOUNT.", file=sys.stderr)
        return 2

    result = backfill_mlab(
        mlab.make_client(),
        AdlsLanding(args.account),
        args.start,
        args.end,
        skip_existing=args.skip_existing,
    )
    print(
        f"Done: {len(result.landed)} landed, {len(result.skipped)} skipped, "
        f"{len(result.empty)} empty {[d.isoformat() for d in result.empty]}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

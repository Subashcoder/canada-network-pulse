# ADR-0002: Querying M-Lab: source table, quality flags and cost

**Status:** Accepted (Dec 21, 2026). First draft Dec 12; quality flags and cost measurements added Dec 21.

## Context

- The project needs test-level M-Lab NDT data for Canada: one row per speed test, with throughput, latency, loss, the client's network (ASN) and location.
- Queries run as the `measurement-lab` project, so M-Lab pays, but they use M-Lab's shared quota. The pipeline backfills 12 months and later re-pulls recent days.
- BigQuery bills by **bytes in the columns read across the whole `date` partition**, not by rows returned. Filtering on `client.Geo.CountryCode = 'CA'` cuts the rows returned, not the bytes. Only the `date` partition filter and the column list change the cost.
- M-Lab's recommended "unified" views remove bad tests using quality flags (`filter.*`). The plain `ndt7` table has no `filter` struct.

### Units

The BigQuery console labels sizes "MB" / "GB" but reports **MiB / GiB** (1 MiB = 1,048,576 bytes). The Python dry runs (`job.total_bytes_processed / 1e6`) are **exact decimal MB**. The same query showed 324 "MB" in the console and 340 MB in Python. From Dec 21 on, every figure comes from the Python dry run unless marked *console*.

## Decision 1: table — `ndt.ndt7`, not `ndt.ndt7_union`

### Evidence (Dec 12, console; date = 2026-12-01, CountryCode = 'CA')

| | `ndt7_union` | `ndt7` |
|---|---|---|
| CA rows | 196,731 | 192,541 |
| Duplicate `id`s / NULL `id`s | none | none |
| Bytes, `date`, `id`, `CountryCode` only | 38.66 GiB | 324 MiB |

- Coverage gap: 4,190 rows (≈2.1%), the host-managed servers that only the union includes.
- The union scans ≈39 GiB per day whatever columns are selected; `ndt7` is ≈120× cheaper for the same columns.

## Decision 2: quality flags — rebuild M-Lab's filter from raw `ndt7` columns

### Options

1. **Query `ndt_intermediate.extended_ndt7_downloads` / `_uploads`**, which carry the `filter` struct.
2. **Stay on raw `ndt7`** and rebuild the flags, copying M-Lab's logic from those views' SQL.

### Evidence

Option 1, dry run with our 14 columns plus the 10 flags, downloads only: **39.21 GiB (console) ≈ 42.1 GB** per day, ≈15 TB for 12 months. Rejected.

Reading the view's SQL (BigQuery console → Details → Query, Dec 21) showed:
- every flag is computed from raw `ndt7` columns, so option 2 is possible
- `IsError` and `IsPlatformAnomaly` are hard-coded `False` by M-Lab, so skipping them loses nothing
- the cost comes from building the whole `FinalSnapshot` (the last element of the large `ServerMeasurements` array) and the other extra columns in that layer. *Not verified:* whether `ndt7_union` is expensive for the same reason.

**Cost of each column on its own** (Python dry runs, `SELECT <column>` with the same filters; own cost = result − 78.5 MB baseline for the `CountryCode` filter column):

| Column | Own cost per day | Needed for |
|---|---|---|
| `parser.ArchiveURL` | 647 MB | `IsProduction` |
| `ServerMeasurements[last].TCPInfo.BytesAcked` | 634 MB | `IsSmall`, `IsComplete` |
| `raw.Download.ClientMetadata.Name` | 294 MB | `IsEarlyExit` |
| `client.Network.ASName` | 178 MB | ISP name |
| `raw.ClientIP` | 157 MB | `IsOAM`, `_IsRFC1918` |
| `raw.Download.UUID` | 153 MB | valid-test filter |
| `raw.Download.StartTime`, `EndTime` | 61 MB | `IsShort`, `IsLong` |
| `client.Geo.City` | 60 MB | location |
| `server.Machine` | 46 MB | `IsProduction` (replacement) |

Reading **one field** from the array (`BytesAcked`) instead of the whole snapshot is what makes option 2 affordable.

**Testing cheaper replacements for the two expensive flags** (one real query, ≈1.6 GB; date = 2026-12-01, CA downloads, n = **111,089**):

| Flag | Replacement tested | Exact count | Disagree | Verdict |
|---|---|---|---|---|
| `IsComplete` | `MeanThroughputMbps IS NOT NULL` | 1,415 incomplete | 1,415 (1.27%) | ❌ throughput is filled even when the final snapshot is missing |
| `IsSmall` | `MeanThroughputMbps × duration_ms × 125 < 8192` | 308 small | 302 (0.27%) | ❌ misses 302 of 308 |
| `IsProduction` | same regex on `server.Machine + '-' + server.Site` | 111,089 production | 0, 0 NULL | ✅ |

Rule set before running: accept a replacement only if it disagrees on < 0.1% of tests.

### Decision

Option 2: raw `ndt7` with M-Lab's logic copied, plus these changes:

| M-Lab flag | What we land | Where the rule is applied |
|---|---|---|
| `IsComplete`, `IsSmall` | `final_snapshot_bytes` (last `BytesAcked` for downloads, last `BytesReceived` for uploads) | staging: `IS NOT NULL`; `< 8192` |
| `IsShort`, `IsLong` | `test_duration_ms` | staging: `< 9000` ms; `> 60000` ms |
| `IsEarlyExit` | `is_early_exit` (downloads only; M-Lab sets `False` for uploads) | SQL |
| `IsOAM`, `_IsRFC1918` | `is_oam`, `is_rfc1918` booleans | SQL, so **no IP address leaves BigQuery** |
| `IsProduction` | `is_production` from `server.Machine` + `server.Site` | SQL |
| `IsError`, `IsPlatformAnomaly` | nothing (always `False` in M-Lab's views) | — |

Staging combines these into `is_valid_test` following M-Lab's `IsValidBest` (copied from `ndt.unified_downloads`):
`IsComplete AND IsProduction AND NOT IsError AND NOT IsOAM AND NOT IsPlatformAnomaly AND NOT IsSmall AND (NOT IsShort OR IsEarlyExit) AND NOT IsLong AND NOT _IsRFC1918`.

Other choices in the same query:
- **One query for both directions.** Shared columns (geo, ASN, throughput) are read once; `IF(raw.Download.UUID IS NOT NULL, …download field…, …upload field…)` picks direction-specific fields. Two queries would read the shared columns twice.
- **`has_both_directions`** (free; both UUIDs are already read): a dbt test expects it to be always false.
- **`client.Geo.Subdivision1ISOCode`** (province code) instead of `client.Geo.Region`, which M-Lab's views mask to NULL.
- **`server.Geo.CountryCode`** is landed so staging can flag Canadian clients that tested against an overseas server.
- **One query per day**, with the date as a query parameter (`@run_date`) and `maximum_bytes_billed` = 10 GB, so a query that loses its partition filter fails instead of scanning terabytes. The table is partitioned by `date`, so one-day queries scan the same bytes as month-long ones, with less memory and simpler retries.

### Final cost

Python dry run of the final query (both directions, all flag inputs), date = 2026-12-01: **3.2 GB per day, ≈1.2 TB for a 12-month backfill**. That is about 13× less than M-Lab's extended view for downloads alone.

### First real landing (2026-12-01, run `20261221T222610Z-2300d612`)

| Check | Result |
|---|---|
| Rows | 192,541 (the same as the Dec 12 count: the UUID filter removed none) |
| Downloads / uploads | 111,089 / 81,452 |
| Distinct `id` | 192,541 (unique) |
| `has_both_directions` | false for every row |
| No final snapshot (`is_complete` = false) | 2,080: 1,415 downloads (1.3%, the same as the comparison query) + 665 uploads (0.8%) |
| Parquet size | 9.1 MB |

## Consequences

- Lose ≈2.1% of Canadian tests (host-managed servers). *Open:* check whether the gap is skewed by province or ISP, or record it as a caveat in `FINDINGS.md`.
- Our `is_valid_test` follows M-Lab's `IsValidBest` with one small difference: `IsComplete` tests the last snapshot's byte counter for NULL, not the whole snapshot.
- `IsProduction`'s replacement was only checked on a day where every test was production. Both versions read the same `mlabN-xxxNN` name, so the risk is low, but non-production rows were not seen.
- **Uploads have no packet-loss KPI.** M-Lab's view replaces `LossRate` with NULL for uploads (the receiver can't tell loss from reordering), but the raw `ndt7` table **does** fill it in: on 2026-12-01 all 81,452 uploads had a value. We land the raw value (bronze stays a copy of the source), and staging sets `loss_rate` to NULL for uploads.
- If M-Lab changes the flag logic, staging can follow without a re-pull for the limits we apply there (duration, bytes); a change to the SQL-side flags needs a re-pull.
- The daily re-pull multiplies the cost by its look-back window (3 days = ≈9.6 GB per day). *Open:* measure how late M-Lab rows really arrive before fixing the window.
- `id` is the candidate primary key. Deduplicate re-pulled rows in staging (latest `_ingested_at`) and test `unique` + `not_null`.

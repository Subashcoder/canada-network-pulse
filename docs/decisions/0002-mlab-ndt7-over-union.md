# ADR-0002: Querying M-Lab: ndt7 over ndt7_union (cost vs coverage)

**Status:** Draft notes (Dec 12, 2026). Write it up properly in Week 1.

## Context

- The project needs test-level M-Lab NDT data for Canada: one row per speed test, with throughput (`a.MeanThroughputMbps`) and latency (`a.MinRTT`).
- Queries run as the `measurement-lab` project, so M-Lab pays, but they still use M-Lab's shared quota. The pipeline will backfill 12 months and re-pull the last 3 days every day.
- BigQuery bills by bytes scanned, not rows returned. Filtering on `client.Geo.CountryCode` does not reduce bytes; only the `date` partition filter does.

## Options

1. **`measurement-lab.ndt.ndt7_union`**: M-Lab-managed and host-managed ndt7 data.
2. **`measurement-lab.ndt.ndt7`**: M-Lab-managed ndt7 data only.

## Evidence (date = 2026-12-01, CountryCode = 'CA')

| | `ndt7_union` | `ndt7` |
|---|---|---|
| CA rows | 196,731 | 192,541 |
| Duplicate `id`s / NULL `id`s | none | none |
| Bytes, full starter query | 39.09 GB | TODO (dry run with `a.*`) |
| Bytes, `date`, `id`, `CountryCode` only | 38.66 GB | 324 MB |

- Coverage gap: 4,190 rows (≈2.1%).
- The union scans ≈39 GB per day whatever columns are selected; `ndt7` is ≈120× cheaper for the same columns.
- Why the union costs more: TODO (view definition + job execution details).

## Decision

Use **`ndt.ndt7`**.

## Consequences

- Lose ≈2.1% of Canadian tests (the host-managed servers). TODO: decide whether to check if the gap is skewed by province or ISP, or to record it as a known caveat in `FINDINGS.md`.
- Scan ≈120× less: the backfill and the daily re-pulls stay small, and the project uses less of M-Lab's shared quota.
- `id` is the candidate primary key. Deduplicate re-pulled rows in staging and test `unique` + `not_null`.

# Data Sources

Details checked Dec 10, 2026. Re-check each source when you start work on it: URLs and schemas change.

---

## 1. M-Lab NDT speed tests (daily, one row per test)

| | |
|---|---|
| **What** | Individual internet speed tests (ndt7 protocol). CIRA's Internet Performance Test uses M-Lab's test with servers at Canadian internet exchange points. |
| **Where** | BigQuery: `measurement-lab.ndt.ndt7` (M-Lab-managed ndt7 data). Chosen over `ndt.ndt7_union` (adds host-managed data) on cost; see the comparison below and ADR-0002. |
| **Access** | 1) Join the **M-Lab Discuss** Google group with your Google account. 2) Run queries *as* project `measurement-lab` (console: select it in the **top project picker**; opening it in Explorer is not enough. With several Google accounts signed in, use the one that joined the group, e.g. add `&authuser=1` to the console URL. CLI: `gcloud config set project measurement-lab`; Python: `bigquery.Client(project="measurement-lab")`). M-Lab then pays for the query. |
| **Service account** | Email support@measurementlab.net to have the service account added to M-Lab Discuss. Needed for the Azure Function. |
| **Cost rules** | Always filter on the partition column `date` (`WHERE date BETWEEN …`). `ndt7_union` includes host-managed tables that refuse to run without it (error: *Cannot query over table … without a filter over column(s) 'date'*), and the filter is what makes BigQuery skip other days. Never save results into tables in your own project (that bills you). `LIMIT` shortens output but does not reduce bytes scanned. |
| **Docs** | https://www.measurementlab.net/data/docs/bq/quickstart/ · https://www.measurementlab.net/tests/ndt/ |
| **Docs quirk** | M-Lab's knowledge-base pages are hosted under `kb.mlab-sandbox.measurementlab.net`. |
| **Known history** | A change to the `ndt7` view broke `unified_downloads` queries in July 2025, so build in fail-loud schema checks. M-Lab staff also note the unified views use far more query quota than querying ndt7 directly. |
| **Precision** | Client location comes from IP geolocation, accurate to about city level. Use it at CSD level only. |
| **What it measures** | End-to-end, user-side internet performance (IP layer): integrity KPIs only (throughput, latency, loss). Tests come from any device on any network, both **fixed broadband** (home Wi-Fi / Ethernet) and **mobile data** (LTE/5G). No RAN KPIs (accessibility, retainability, radio quality); those are operator-only data. |
| **Caveat: fixed vs mobile mixed** | Operators selling both fixed and mobile often use the same ASN, and client IPs are anonymized, so a row usually can't be labelled fixed or mobile. `raw.*.ClientMetadata` may identify the client app/platform: check real values before relying on it. Verify any operator-specific mobile ASNs when building the ASN seed. For a clean mobile view, use Ookla `type=mobile` tiles. |
| **Caveat: whole path measured** | A result includes the user's Wi-Fi, router and device (fixed) or radio conditions (mobile), not only the operator's network. Treat it as user-experienced quality; don't attribute the full gap vs. claimed speeds to the operator. |
| **Caveat: self-selection** | People often test when the connection feels slow, so results lean worse than typical experience, and rural CSDs may have few tests (`is_low_sample` flag). |
| **Caveat: no upload loss** | M-Lab's views set `LossRate` to NULL for upload tests (the receiver can't tell loss from reordering), but the raw `ndt7` table fills it in (all 81,452 uploads on 2026-12-01). Staging sets it to NULL for uploads. Packet loss is a download-only KPI. |
| **Profiling (2026-12-01)** | 192,541 tests: 111,089 downloads, 81,452 uploads; `id` unique; no row has both directions; 2,080 tests with no final snapshot (1,415 downloads = 1.3%, 665 uploads = 0.8%), dropped by `is_valid_test`. 9.1 MB of Parquet per day. |
| **Quality flags** | The raw `ndt7` table has no `filter` struct. We rebuild M-Lab's flags from raw columns; see "Quality flags" below and ADR-0002. |
| **Privacy** | Client IPs are read inside BigQuery only to compute `is_oam` / `is_rfc1918`. No IP address is landed. |
| **Landing path** | `landing/mlab/ndt7/test_date=YYYY-MM-DD/part-0000.parquet` (the folder is `test_date=`, not `date=`, because the Parquet already has a `date` column) |
| **Cost** | ≈3.2 GB scanned per day (Python dry run, Dec 21); ≈1.2 TB for the 12-month backfill. One query per day. |
| **Refresh** | Daily timer re-pulls recent days (late-arriving rows); each re-pulled day costs another ≈3.2 GB. *To do: measure how late rows really arrive before fixing the window (planned: 3 days).* dbt merges on `test_id`. |

### Schema

Full field list (field_path, data_type, description) saved to [`mlab_schema.csv`](mlab_schema.csv), exported from `INFORMATION_SCHEMA.COLUMN_FIELD_PATHS` on Dec 12, 2026.

All starter-query columns confirmed in the schema on Dec 12, 2026: `id` (STRING), `client.Geo.City` (STRING), `client.Geo.Latitude` / `client.Geo.Longitude` (FLOAT64), `client.Geo.Subdivision1Name` (STRING), `server.Site` (STRING), plus the `a.*`, `client.Network.*` and `date` fields. `ndt.ndt7` also has the `a` summary struct.

### Extractor query (final, Dec 21, 2026)

Goes into `ingestion/src/cnp_ingest/sql/mlab_ndt7_canada.sql`. One row per test, both directions. Flag logic copied from `measurement-lab.ndt_intermediate.extended_ndt7_downloads` and `extended_ndt7_uploads` (read Dec 21); the changes are explained in ADR-0002.

```sql
SELECT
  id,
  date,
  IF(raw.Download.UUID IS NOT NULL, 'download', 'upload')        AS direction,
  raw.Download.UUID IS NOT NULL AND raw.Upload.UUID IS NOT NULL  AS has_both_directions,
  a.TestTime                        AS test_time,
  a.MeanThroughputMbps              AS mean_throughput_mbps,
  a.MinRTT                          AS min_rtt_ms,
  a.LossRate                        AS loss_rate,          -- NULL / not meaningful for uploads
  client.Network.ASNumber           AS client_asn,
  client.Network.ASName             AS client_as_name,
  client.Geo.Subdivision1ISOCode    AS client_province_code,
  client.Geo.City                   AS client_city,
  client.Geo.Latitude               AS client_latitude,
  client.Geo.Longitude              AS client_longitude,
  server.Site                       AS server_site,
  server.Geo.CountryCode            AS server_country_code,
  -- Filter inputs
  IF(raw.Download.UUID IS NOT NULL,
     TIMESTAMP_DIFF(raw.Download.EndTime, raw.Download.StartTime, MILLISECOND),
     TIMESTAMP_DIFF(raw.Upload.EndTime,   raw.Upload.StartTime,   MILLISECOND)) AS test_duration_ms,
  IF(raw.Download.UUID IS NOT NULL,
     (SELECT m.TCPInfo.BytesAcked    FROM UNNEST(raw.Download.ServerMeasurements) AS m
        WITH OFFSET AS o ORDER BY o DESC LIMIT 1),
     (SELECT m.TCPInfo.BytesReceived FROM UNNEST(raw.Upload.ServerMeasurements)   AS m
        WITH OFFSET AS o ORDER BY o DESC LIMIT 1))                             AS final_snapshot_bytes,
  raw.Download.UUID IS NOT NULL
    AND 'early_exit' IN (SELECT cm.Name FROM UNNEST(raw.Download.ClientMetadata) AS cm) AS is_early_exit,
  raw.ClientIP IN ('35.193.254.117', '35.225.75.192', '35.192.37.249', '23.228.128.99',
                   '2605:a601:f1ff:fffe::99', '45.56.98.222', '2600:3c03::f03c:91ff:fe33:819',
                   '35.202.153.90', '35.188.150.110')                          AS is_oam,
  (   NET.IP_TRUNC(NET.SAFE_IP_FROM_STRING(raw.ClientIP), 8)  = NET.IP_FROM_STRING('10.0.0.0')
   OR NET.IP_TRUNC(NET.SAFE_IP_FROM_STRING(raw.ClientIP), 12) = NET.IP_FROM_STRING('172.16.0.0')
   OR NET.IP_TRUNC(NET.SAFE_IP_FROM_STRING(raw.ClientIP), 16) = NET.IP_FROM_STRING('192.168.0.0')
  )                                                                            AS is_rfc1918,
  REGEXP_CONTAINS(CONCAT(server.Machine, '-', server.Site),
                  'mlab[1-3]-[a-z][a-z][a-z][0-9][0-9]')                       AS is_production
FROM `measurement-lab.ndt.ndt7`
WHERE date = @run_date                       -- required partition filter, passed as a query parameter
  AND client.Geo.CountryCode = 'CA'
  AND (   raw.Download.UUID NOT IN ('', 'ERROR_DISCOVERING_UUID')
       OR raw.Upload.UUID   NOT IN ('', 'ERROR_DISCOVERING_UUID'))
```

`NULL NOT IN (...)` evaluates to NULL, so the WHERE already drops rows with a NULL UUID.

### Quality flags

M-Lab's unified views keep a test only if `IsValidBest` is true (definition in `ndt.unified_downloads`). Here is how each flag maps to what we land:

| M-Lab flag | M-Lab's rule | Our column | Rule applied in |
|---|---|---|---|
| `IsComplete` | final snapshot exists | `final_snapshot_bytes IS NOT NULL` | staging |
| `IsSmall` | final `BytesAcked` (download) / `BytesReceived` (upload) < 8192 | `final_snapshot_bytes` | staging |
| `IsShort` / `IsLong` | duration < 9 s / > 60 s | `test_duration_ms` | staging |
| `IsEarlyExit` | `"early_exit"` in download `ClientMetadata`; `False` for uploads | `is_early_exit` | SQL |
| `IsOAM` | client IP in M-Lab's list of test IPs | `is_oam` | SQL |
| `_IsRFC1918` | private client IP | `is_rfc1918` | SQL |
| `IsProduction` | regex on `parser.ArchiveURL` | `is_production` (same regex on `server.Machine-server.Site`) | SQL |
| `IsError`, `IsPlatformAnomaly` | hard-coded `False` | — | — |

### Cost measurements

**Dec 12 (console, MiB/GiB; date = 2026-12-01, CountryCode = 'CA')**

| | `ndt.ndt7_union` | `ndt.ndt7` |
|---|---|---|
| CA rows | 196,731 | 192,541 |
| Distinct `id` | 196,731 (no duplicates, no NULLs) | 192,541 (no duplicates, no NULLs) |
| Bytes, 13-column starter query | 39.09 GiB (actual run) | — |
| Bytes, starter query without `a.*` | — | 617.87 MiB (dry run) |
| Bytes, `date`, `id`, `CountryCode` only | 38.66 GiB (dry run) | 324 MiB (dry run) |

- `ndt7` has **4,190 fewer CA rows (≈2.1%)**: the host-managed data that only the union view includes.
- `ndt7_union` scans **≈39 GiB per day whatever columns you select**; `ndt7` scans hundreds of MiB (≈120× less for the same columns).

**Dec 21 (same day and filter)**

| Query | Bytes per day |
|---|---|
| `ndt7`, 14 columns (console) | 969.38 MiB |
| `ndt7`, 14 columns + `is_download` (console) | 998.57 MiB |
| `ndt_intermediate.extended_ndt7_downloads`, 14 columns + 10 flags (console) | 39.21 GiB ≈ 42.1 GB |
| `ndt7` downloads, 14 columns + exact flag inputs (Python) | 2,987.9 MB |
| **Final extractor query, both directions (Python)** | **3.2 GB** |

Per-column costs and the replacement-flag test are in ADR-0002.

### Primary key

`id` checked on 2026-12-01 (CA) in both views: row count = distinct count, no NULLs. Candidate PK. The daily re-pull overlaps earlier days, so bronze will hold duplicates: deduplicate in staging on `id` (keep the latest `_ingested_at`), and enforce `unique` + `not_null` in dbt.

---

## 2. ISED Spectrum Licence Site Data (monthly)

| | |
|---|---|
| **What** | Every site reported under ISED terrestrial spectrum licences: licensee, location, frequencies, bandwidth and technical fields. Since Oct 31, 2024, licensees upload with an updated format that adds fields such as Cell ID, Physical Cell ID, site type and site structure type. |
| **Download** | https://www.ic.gc.ca/engineering/SMS_TAFL_Files/Site_Data_Extract_FX.zip (terrestrial) |
| **Field descriptions** | https://ised-isde.canada.ca/site/spectrum-management-system/sites/default/files/documents/Field%20Descriptions%20-%20Descriptions%20des%20champs_0.pdf |
| **Download page** | https://ised-isde.canada.ca/site/spectrum-management-system/en/download-sms-data (the page showed an extract date of 2026-12-01) |
| **Refresh** | ISED refreshes the raw extract about monthly. Download on the 3rd of each month and skip it if the SHA-256 hash is unchanged. |
| **Landing path** | `landing/ised/site_data/extract_month=YYYY-MM/` (keep the original ZIP + extracted CSVs) |
| **Licence** | Government of Canada open data; check the terms on the download page. |
| **Week 1 profiling notes** | *(fill in: row count, columns, candidate natural key, duplicates, nulls)* |

---

## 3. Ookla Open Data: Speedtest performance tiles (quarterly)

| | |
|---|---|
| **What** | Fixed and mobile Speedtest results aggregated into zoom-16 Web Mercator tiles (~610 m), one file per type per quarter |
| **Where** | `s3://ookla-open-data/parquet/performance/type={fixed\|mobile}/year=YYYY/quarter=Q/YYYY-MM-01_performance_{type}_tiles.parquet` (region `us-west-2`, no AWS account needed) |
| **HTTPS (for ADF)** | `https://ookla-open-data.s3.amazonaws.com/parquet/performance/type=mobile/year=2024/quarter=4/2024-10-01_performance_mobile_tiles.parquet` (pattern) |
| **Key columns** | `quadkey`, `tile` (WKT polygon), `avg_d_kbps`, `avg_u_kbps`, `tests`, `devices`. Also confirm latency columns (e.g. `avg_lat_ms`) when you open the file. |
| **Volume tip** | Files are global, so filter to Canada's bounding box in bronze and do the exact CSD join later |
| **Attribution (required in README/report)** | "Speedtest® by Ookla® Global Fixed and Mobile Network Performance Maps. Based on analysis by Ookla of Speedtest Intelligence® data for [DATA TIME PERIOD]. Provided by Ookla and accessed [DAY MONTH YEAR]. Ookla trademarks used under license." |
| **Licence** | Check the licence in the `teamookla/ookla-open-data` GitHub repo before publishing (expect a non-commercial licence; a portfolio is fine) |
| **Landing path** | `landing/ookla/type=…/year=…/quarter=…/` |
| **Prior art** | Cybera (Alberta) compared this data with the StatCan/ISED broadband map: github.com/cybera/ookla-statcan-analysis. Read it, cite it, and don't copy it. |

---

## 4. National Broadband Data (ISED, about yearly)

| | |
|---|---|
| **What** | Claimed broadband availability by provider and technology. Speed markers: 5/1, 10/2, 25/5 and 50/10 Mbps. A hexagon counts as covered for a marker when over 75% of its dwellings have access. Also published per 250 m road segment. |
| **Where** | https://open.canada.ca/data/en/dataset/00a331db-121b-445d-b119-35dbbe3eedd9 (record last modified Nov 27, 2025) |
| **Hexagon geometry** | Hexagonal Grid of Canada: 516,322 hexagons of about 25 km². https://open.canada.ca/data/en/dataset/4129e42c-bfa6-40f1-9b2a-19dc04136bb4 |
| **Context** | CRTC target: 100% of households with 50/10 unlimited by 2031 |
| **Licence** | Open Government Licence – Canada |
| **Landing path** | `landing/nbd/release=YYYY-MM-DD/` |

---

## 5. Statistics Canada: 2021 Census geography

| | |
|---|---|
| **What** | Census subdivision (CSD) cartographic boundary file + population and dwelling counts by CSD |
| **Where** | StatCan "2021 Census – Boundary files" page (CSD, cartographic) and the population/dwelling counts table by CSD |
| **Processing** | GeoPandas → reproject to WGS84 (EPSG:4326) → WKT → Parquet. Polyfill to H3 res 7 in dbt (`int_geo__csd_h3`). |
| **Licence** | Statistics Canada Open Licence |
| **Landing path** | `landing/statcan/csd_boundaries/`, `landing/statcan/csd_population/` |

---

## 6. Stretch: OpenCelliD

| | |
|---|---|
| **What** | Crowdsourced cell IDs with MCC/MNC, radio type (GSM/UMTS/LTE/NR), location, sample counts |
| **Access** | Free API key at opencellid.org; full database download limited to once per day; filter MCC 302 (Canada) |
| **Licence** | CC BY-SA 4.0 (share-alike: attribute, and license derived data the same way) |

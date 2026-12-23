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

## 2. ISED Spectrum Licence Site Data (refresh not stated; about monthly assumed)

| | |
|---|---|
| **What** | Every site reported under ISED terrestrial spectrum licences: licensee, location, frequencies, bandwidth and technical fields. Since Oct 31, 2024, licensees upload with an updated format that adds fields such as Cell ID, Physical Cell ID, site type and site structure type. |
| **Download** | https://www.ic.gc.ca/engineering/SMS_TAFL_Files/Site_Data_Extract_FX.zip (terrestrial) |
| **Field descriptions** | https://ised-isde.canada.ca/site/spectrum-management-system/sites/default/files/documents/Field%20Descriptions%20-%20Descriptions%20des%20champs_0.pdf |
| **Download page** | https://ised-isde.canada.ca/site/spectrum-management-system/en/download-sms-data (the page showed an extract date of 2026-12-01) |
| **Upload format (allowed codes)** | https://ised-isde.canada.ca/site/spectrum-management-system/en/spectrum-management-system-data/text-format-spectrum-licence-site-data-upload · FAQ: `…/faq-spectrum-licence-site-data-upload` |
| **Refresh** | **Not stated by ISED.** "About monthly" is our assumption; record the `Last-Modified` dates we see. The server sends `Last-Modified` and `ETag`, so check those first (HEAD request) and confirm with a SHA-256 of the ZIP. Skip if unchanged. |
| **Landing path** | (ADR-0008) `ised/site_data/extract_date=YYYY-MM-DD/part-0000.parquet` (bronze reads this; every column as text, no contact columns) · `ised/site_data_rejected/extract_date=…/rejected.csv` (invalid rows, contact fields blanked) · `ised/site_data_archive/extract_date=…/Site_Data_Extract_FX.zip` (the original file). The date comes from the server's `Last-Modified` (UTC). |
| **Licence** | The download page links only ISED's general terms: https://www.ic.gc.ca/eic/site/icgc.nsf/eng/h_07033.html. Confirm before publishing derived data. |
| **Not needed** | `Site_Data_Extract_ES.zip` (satellite), `TAFL_*.zip` (radio authorizations, a different licensing system), 6 GHz and white-space CSVs |

**First landing (2026-12-22, run `20261222T190539Z-1f82e26a`):** extract 2026-12-01 · 2,201,523 rows in `part-0000.parquet` (67,916,618 bytes: about 19× smaller than the CSV and smaller than the ZIP, without the 3 contact columns and with the 3 lineage columns) · 944 rows in `rejected.csv` (549,366 bytes) · ZIP 74,547,317 bytes.

### Profile of the 2026-12-01 extract (probed 2026-12-22, laptop, pyarrow)

**The file**

| Measure | Value |
|---|---|
| `Last-Modified` / `ETag` | Tue, 01 Dec 2026 05:07:00 GMT / `"4718075-6618b7f0a6500"` |
| ZIP | 74,547,317 bytes, SHA-256 `77621dfc6df36e2418e1a3d4f3e8fb80b3cfec6f901bcc6ef2ee802ea6784f2a` |
| Contents | one file, `Site_Data_Extract_FX.csv`, 1,286,649,731 bytes (≈17× the ZIP) |
| Format | UTF-8 **with BOM**, comma-delimited, every value quoted, header row; 61 columns (as in the PDF) |
| Lines / rows | 2,202,468 lines = header + 2,202,467 rows (no line breaks inside values) |
| Valid rows | **2,201,523** (61 fields); **944 invalid** (0.043%): 15 with 62 fields, 899 with 63, 30 with 64 |
| In memory | 1.42 GB as text in Arrow → the Function version must stream the CSV in batches |

**Invalid rows.** All 944 contain a `"` inside a value (944 rows with quotes = 944 invalid rows). In the example rows (licensee Skysurf Canada Communications Inc., upload 2026-09-10), the `location` address holds commas inside quotes ISED didn't escape (shape `""…, …, ON K4P 1A1""`), so the address splits into 2–4 fields and every later column shifts right. Decision: **don't repair; quarantine** the raw lines, count them in the manifest. Owners of all 944 are still to be checked (from the quarantine file).

**Column names.** snake_case, but 7 end in `*` (`upload_date*`, `subservice_id*`, `licence_category*`, `area_id*`, `area_name*`, `account_number*`, `licensee_name*`), and the file starts with a BOM. Rename by removing `*` and the BOM only; keep the original header in the manifest. The names differ from the PDF's labels (e.g. `date_last_changed` = "Date of Last Modification", `physical_id` = "Physical Cell Identification").

**Columns (2,201,523 valid rows; empty string counted as null)**

| Column | Null % | Distinct | Notes |
|---|---|---|---|
| `upload_date` | 0.0% | 63 | 2024-11-08 → 2026-11-30: the extract holds each licensee's latest upload since the new format (Nov 2024) |
| `licence_number` | 0.0% | 5,760 | |
| `licence_category` | 0.0% | 19 | **names the band**: PCS 839,359 · AWS 256,104 · **3500B 239,377** · MBS 188,167 · 600B 164,154 · BRS 134,640 · AWS-3 131,968 · CELL 106,384 · **3800B 80,839** · AWS-4 19,506 · PCSG 18,596 · RAC 15,043 · … |
| `subservice_id` | 0.0% | 4 | 872 · 871 · 870 · 876 (4 rows) |
| `licensee_name` | 0.0% | 51 | Bell Mobility Inc. 1,113,267 · Rogers Communications Canada Inc. 417,598 · TELUS Communications Inc. 318,932 · `Vid□otron lt□e` 81,072 · `Telus □ Regulatory Affairs` 52,569 (accented characters shown as □ by the terminal; exact spelling to read in bronze) · Xplore Inc. 44,228 · Sasktel (AWS/PCS) 24,157 · Saskatchewan Telecommunications 23,176 · FIDO SOLUTIONS INC. 19,976 · Bell Canada 18,981 · Bragg Communications Inc. 17,749 · The Railway Association of Canada 15,043 |
| `contact_name`, `business_telephone`, `email_address` | 0.0% | 37 / 42 / 38 | named regulatory contacts: **personal data, not needed** |
| `location` | 0.0% | 68,798 | free-text address, includes junk such as `....`; not used (coordinates are the location) |
| `station_type` | 0.0% | 1 | always `FX` (36 rows empty): no information |
| `technology` | 0.0% | 8 | LTE 1,435,460 · 5GNR 514,327 · 5GDSS 163,605 · HSPA 49,162 · GSM 20,308 · Other 18,582 · Wi-Fi 26 · WiMax 17. Spelling differs from the spec (`WI-FI`, `WIMAX`, `OTHER`) |
| `cell_id` | 0.8% | 696,241 | format `610-56015-140778793`: no `302` country prefix, unlike the spec |
| `physical_id` | 2.2% | 1,955 | |
| `province_code` | 0.0% | 13 | ON 1,039,161 · QC 400,278 · AB 206,593 · BC 206,111 · MB 98,834 · … |
| `latitude` / `longitude` | 0.0% | 52,332 / 51,017 | |
| `site_type` | 0.0% | 2 | O 1,946,878 · I 254,609 (no `U`) |
| `structure_type` | 0.0% | 6 | T 1,155,653 · R 567,264 · O 269,829 · P 194,425 · S 11,050 · M 3,266 (no `F`) |
| `date_last_changed` | 0.0% | 4,908 | 2001-06-26 → 2026-11-30 |
| `record_id` | 0.0% | 130,360 | **not a key** (≈17 rows per value) |
| `tx_frequency` / `rx_frequency` | 0.0% | 1,066 / 1,068 | MHz |
| `tx_power` | 0.0% | 1,019 | PDF says dBm, but values like `6.325`, `.502` look like watts: **unit unclear**, not used |
| `downlink_allocation` | 0.0% | 18 | 100 · 75 · 0 · 73 …; meaning unverified, not used |
| antenna beamwidths | 13.5% | | other antenna columns ≤ 0.6% null |

Other columns (radio/antenna models, manufacturers, certification numbers, heights, azimuth, gain, line loss) are ≤ 0.6% null and not needed for the questions.

**Grain.** One row is a sector/antenna/channel, not a site: the same antenna appears once per azimuth (e.g. 70°, 190°, 310°). Counting sites needs distinct coordinates.

**Empty rows.** 36 rows have no `station_type`, `technology`, `site_type` or `structure_type`. Keep them in bronze; staging filters them, with a test that records the count.

**Encoding.** Arrow validates UTF-8 while parsing and read the file without errors. So `Vid□otron` in the Git Bash output is most likely the terminal (Python printing cp1252 to a UTF-8 console), not the data; confirm when reading the names in bronze.

### Where each finding is handled

| Layer | ISED rules |
|---|---|
| Landing (extractor) | HEAD + SHA-256 change detection; keep the original ZIP; strip the BOM, remove `*` from names; every column as text; **drop the 3 contact columns** (data minimization; ADR to write); quarantine invalid lines; manifest with `sha256`, `etag`, `last_modified`, original header, `rejected_rows`; stream in batches |
| Bronze | Auto Loader, as landed |
| Staging | types, trim and case (`Wi-Fi` → `WI-FI`), drop the 36 empty rows, key tests |
| Intermediate / marts | licensee → operator (`dim_operator` seed: Bell Mobility + Bell Canada, Rogers + Fido, TELUS × 2, SaskTel × 2; exclude the Railway Association from consumer analysis), licence category → band (seed, cite ISED), coordinates → CSD (point-in-polygon, ADR-0003), SCD2 snapshot (history starts with our first extract) |

### Still to profile (in Databricks SQL on bronze, Week 2)

- the composite key (candidates: `licence_number + record_id` + `tx_frequency` / `tx_ant_azimuth` / `cell_id`); exact duplicate rows
- distinct sites by coordinates, overall and for 3500B / 3800B; do all coordinates fall inside Canada?
- `tx_frequency` ranges per licence category (cross-check the band seed)
- which licensees the 944 quarantined lines belong to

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

## 5. Statistics Canada: 2021 Census geography (static; manual download)

| | |
|---|---|
| **What** | (1) CSD cartographic boundary file `lcsd000b21a_e` (2021, shapefile, English). (2) Table **17-10-0155-01** *Population estimates, July 1, by census subdivision, 2021 boundaries*, 2001–2025, annual. The table replaces 17-10-0142 (its note 7). |
| **Where** | StatCan's 2021 Census boundary files page (CSD, cartographic, shapefile) and the table's page (download the full table as CSV). Reference guide 92-160-G describes the boundary file. |
| **Access** | StatCan's pages block scripted downloads, so both ZIPs are downloaded by hand and landed from a local device: `python -m cnp_ingest.cli statcan --boundaries <ZIP> --population <ZIP>`. `_source_uri` is `local-upload:<file name>`; the manifest records the SHA-256, size, file time and original name, never the local path. |
| **Licence** | Statistics Canada Open Licence |
| **Landing path** | `statcan/csd_boundaries/census_year=2021/`, `statcan/csd_population/ref_end_year=YYYY/` (one partition per release, named by its latest year), plus `…_archive/` with each original ZIP |
| **Processing** | Landing: shapefile → Parquet as published (WKB, EPSG:3347, invalid shapes included; names lowercased, geometry column `geometry`); population every row, year and column as text. Silver: `make_valid`, point-in-polygon matching (ADR-0003), no simplification; population from the newest partition, `..` → NULL (never 0); density = population ÷ `LANDAREA`. |

### Profile: boundary file (probed 2026-12-22)

| Check | Result |
|---|---|
| File | ZIP 155,981,521 bytes; members `.shp` (314,292,720 bytes), `.shx`, `.dbf`, `.prj`, `.xml` |
| Rows and key | 5,161 CSDs; `CSDUID` (7 chars) and `DGUID` (21) unique, no nulls; `DGUID` = `2021A0005` + `CSDUID` |
| Fields | `CSDUID`, `DGUID`, `CSDNAME`, `CSDTYPE`, `LANDAREA` (km², land only), `PRUID`; UTF-8 names (accents read correctly) |
| CRS | EPSG:3347, NAD83 / Statistics Canada Lambert (metres) |
| Shapes | 4,078 Polygon + 1,083 MultiPolygon; 19,580,418 vertices (median 280; largest Qikiqtaaluk 3,545,024) |
| Invalid | 54, all ring self-intersection (Sask. 23, Ont. 7, Man. 7, Que. 6, B.C. 5, Alta. 3, Nvt. 2, P.E.I. 1). `make_valid` fixes all; area change +0.000000% |
| `LANDAREA` | total 8,788,703 km²; min 0.0034 km²; no zeros |
| Simplification | fails the pass mark at 25, 50, 100 and 250 m (worst CSD 13.153% area change at 25 m), so none is used (ADR-0003) |
| Landed size | Parquet 257.9 MB (local parse, 4 s) |

### Profile: population table 17-10-0155-01 (probed 2026-12-22)

| Check | Result |
|---|---|
| File | ZIP with `17100155.csv` (16,725,685 bytes; UTF-8 BOM, LF, every field quoted) and `17100155_MetaData.csv` |
| Header | `REF_DATE, GEO, DGUID, UOM, UOM_ID, SCALAR_FACTOR, SCALAR_ID, VECTOR, COORDINATE, VALUE, STATUS, SYMBOL, TERMINATED, DECIMALS` |
| Rows | 130,025 = 5,201 geographies × 25 years (2001–2025) |
| Match to boundaries | 5,161 CSDs × 25 = 129,025 rows, joined on `DGUID`; 0 CSDs missing, 0 duplicates. The other 1,000 rows are 40 aggregate geographies (Canada, provinces/territories, CSD size groups per note 5) |
| `..` | "not available for a specific reference period" (symbol legend). 816 rows, every one with an empty `VALUE`; no `..` row has a value |
| Empty CSD values | 780 rows: 41 CSDs per year in 2001–2018, 6 per year in 2019–2025. The 6 have no estimate in any year: Region 1–6, Unorganized (N.W.T., `CSDTYPE` NO) |
| 2025 | CSD total 41,650,504; 271 CSDs at 0 (real zeros, keep them); max 3,271,830 |
| Revisions (note 4) | final intercensal to 2020, final postcensal 2021, updated postcensal 2022–2024, **preliminary** postcensal 2025: each release revises earlier years |

Still to check in bronze/staging: CSD rows add up to the province rows (dbt test); how many CSDs are smaller than one H3 res 7 cell (~5.16 km²); how many test and site points match no CSD.

---

## 6. Stretch: OpenCelliD

| | |
|---|---|
| **What** | Crowdsourced cell IDs with MCC/MNC, radio type (GSM/UMTS/LTE/NR), location, sample counts |
| **Access** | Free API key at opencellid.org; full database download limited to once per day; filter MCC 302 (Canada) |
| **Licence** | CC BY-SA 4.0 (share-alike: attribute, and license derived data the same way) |

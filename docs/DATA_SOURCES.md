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
| **Landing path** | `landing/mlab/ndt7/test_date=YYYY-MM-DD/part-0000.parquet` |
| **Refresh** | Daily timer re-pulls the last 3 days (late-arriving rows). dbt merges on `test_id`. |

### Schema

Full field list (field_path, data_type, description) saved to [`mlab_schema.csv`](mlab_schema.csv), exported from `INFORMATION_SCHEMA.COLUMN_FIELD_PATHS` on Dec 12, 2026.

All starter-query columns confirmed in the schema on Dec 12, 2026: `id` (STRING), `client.Geo.City` (STRING), `client.Geo.Latitude` / `client.Geo.Longitude` (FLOAT64), `client.Geo.Subdivision1Name` (STRING), `server.Site` (STRING), plus the `a.*`, `client.Network.*` and `date` fields. `ndt.ndt7` also has the `a` summary struct.

### Starter query

```sql
-- ingestion/src/cnp_ingest/sql/mlab_ndt7_canada.sql
SELECT
  id                              AS test_id,
  date                            AS test_date,
  a.TestTime                      AS test_ts_utc,
  a.MeanThroughputMbps            AS throughput_mbps,
  a.MinRTT                        AS min_rtt_ms,
  a.LossRate                      AS loss_rate,
  client.Network.ASNumber         AS client_asn,
  client.Network.ASName           AS client_as_name,
  client.Geo.Region               AS client_region,
  client.Geo.City                 AS client_city,
  client.Geo.Latitude             AS client_lat,
  client.Geo.Longitude            AS client_lon,
  server.Site                     AS server_site
FROM `measurement-lab.ndt.ndt7`
WHERE date BETWEEN @start_date AND @end_date   -- required partition filter
  AND client.Geo.CountryCode = 'CA'
```

### Source comparison: `ndt7_union` vs `ndt7` (run Dec 12, 2026; date = 2026-12-01, CountryCode = 'CA')

| | `ndt.ndt7_union` | `ndt.ndt7` |
|---|---|---|
| CA rows | 196,731 | 192,541 |
| Distinct `id` | 196,731 (no duplicates, no NULLs) | 192,541 (no duplicates, no NULLs) |
| Bytes, full starter query | 39.09 GB (actual run) | *TODO: dry-run with `a.*` included* |
| Bytes, full query without `a.*` | — | 617.87 MB (dry run) |
| Bytes, `date`, `id`, `CountryCode` only | 38.66 GB (dry run) | 324 MB (dry run) |

- `ndt7` has **4,190 fewer CA rows (≈2.1%)**: the host-managed data that only the union view includes.
- `ndt7_union` scans **≈39 GB per day whatever columns you select**; `ndt7` scans hundreds of MB (≈120× less for the same columns). Selecting fewer columns barely changes the union's cost.
- Cause of the union's cost: *TODO: check the view definition (`INFORMATION_SCHEMA.VIEWS`) and the job's execution details.*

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

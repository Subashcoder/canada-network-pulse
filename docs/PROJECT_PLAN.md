# Canada Network Pulse: Project Plan

> **Owner:** Subash Rokka
> **Plan written:** Dec 10, 2026
> **Build window:** Dec 14, 2026 → Jan 24, 2027 (6 weeks, about 10–12 h/week)
> **MVP checkpoint:** Jan 3, 2027 (end of Week 3)
> **Stack:**
> - Azure: Functions, ADLS Gen2, Key Vault, Data Factory
> - Azure Databricks: Unity Catalog, Auto Loader, Jobs, single-node cluster compute, H3
> **Budget:** about USD 60 in total, pay-as-you-go (see §8)
> - dbt Core with dbt-databricks
> - Terraform, GitHub Actions, Power BI Desktop
>
> **Companion files:**
> - `docs/DATA_SOURCES.md`: URLs, access steps and quirks
> - `docs/PROGRESS.md`: status and session log
> - `CLAUDE.md`: working rules for Claude Code

---

## 1. What this project is

A lakehouse on Azure that measures how Canadian internet and mobile networks really perform. It compares measured speeds with what the official coverage maps claim, and with where licensed radio sites are deployed.

It combines five public sources:
- crowdsourced speed tests: M-Lab (daily, one row per test) and Ookla (quarterly tiles)
- ISED's licensed radio sites (monthly)
- the National Broadband Data coverage map (yearly)
- Statistics Canada census geography

### The four questions the analysis answers

1. **Claimed vs measured.** Where does the National Broadband Data say 50/10 Mbps is available while measured median speeds fall short? Break it down by province, census subdivision (CSD), and rural vs urban.
2. **Peak-hour quality indicators (KQIs) by ISP.** Compare evening and off-peak throughput, latency and loss, by operator and province. This mirrors the Huawei CEM KQI work.
3. **Spectrum deployment vs experience.** Does the density of mid-band (3500/3800 MHz) sites track mobile speeds by region?
4. **Rural–urban gap trend.** How does the gap change quarter over quarter?

### Why this project (career fit)

- **Closes resume gaps:**
  - a public, deep dbt project
  - Databricks beyond the certificate: Unity Catalog, Auto Loader, Jobs, H3
  - Azure engineering habits: Functions, Key Vault, managed identity, Data Factory, Terraform
  - CI/CD
  - layered data quality
- **Continues the story:** Huawei CEM (KQIs for Ncell, 24M subscribers) → Telus 5G capacity analytics → this project on open Canadian data.
- **Target roles:**
  - telecom / network performance analyst
  - analytics engineer
  - data engineer at Azure + Databricks shops (banks, consultancies, telecoms)
- **Honest framing:** this is portfolio work, not production. Every number in the README or resume comes from real query output.

### What it is NOT

- Not a streaming project. F1 Insights already covers Kafka and real-time work.
- Not ML-first. There is only an optional baseline at the end, if there is time.
- Not a tour of every Azure service. Each tool has a reason to be there (see ADRs in `docs/decisions/`).

---

## 2. Architecture

```mermaid
flowchart LR
  subgraph SRC[Sources]
    A[M-Lab NDT<br/>BigQuery · daily]
    B[ISED site data<br/>ZIP · monthly]
    C[Ookla tiles<br/>Parquet · quarterly]
    D[National Broadband Data<br/>CSV · yearly]
    E[StatCan census geo<br/>one-off]
  end
  subgraph AZ[Azure]
    F[Azure Functions<br/>Python extractors]
    G[Data Factory<br/>HTTP copy]
    H[(ADLS Gen2<br/>landing)]
    K[Key Vault]
  end
  subgraph DBX[Azure Databricks · Unity Catalog]
    I[Bronze<br/>Auto Loader]
    J[dbt<br/>staging → intermediate → marts]
    L[Single-node cluster<br/>dbt + BI compute]
  end
  A --> F
  B --> F
  D --> F
  E --> F
  C --> G
  F --> H
  G --> H
  K -. secrets .-> F
  H --> I --> J --> L --> M[Power BI · findings]
```

**Cross-cutting pieces:**
- Databricks Jobs: orchestration, deployed with an Asset Bundle. The job is **event-driven**: a **file arrival trigger** on `landing/_manifests/` starts bronze → dbt when an extractor finishes. Each extractor writes its run manifest **last**, as the completion marker (ADR-0007).
- dbt tests and source freshness
- GitHub Actions: CI and deploy
- Terraform: all Azure resources

| Layer | Where | Written by | Contents |
|---|---|---|---|
| Landing | ADLS `landing/` container | Functions, ADF, CLI backfill | Raw files exactly as received, plus run metadata |
| Bronze | UC schema `bronze` | Auto Loader (Python, `availableNow`) | One Delta table per source file type. Raw columns + `_source_file`, `_ingested_at`, `_rescued_data` |
| Silver | UC schemas `staging`, `intermediate` | dbt | Typed, renamed, deduplicated, geocoded, operator-resolved |
| Gold | UC schemas `marts`, `snapshots` | dbt | Dimensions, facts and analysis marts with enforced contracts |

**Unity Catalog names:**
- catalogs: `cnp_dev` (development and the daily job) and `cnp_ci` (throwaway schemas for CI)
- schemas: `bronze`, `staging`, `intermediate`, `marts`, `snapshots`, `seeds`

---

## 3. Data sources (summary; full details in `DATA_SOURCES.md`)

| # | Source | Access | Refresh | Load pattern | Role in model |
|---|---|---|---|---|---|
| 1 | **M-Lab NDT** (`measurement-lab.ndt.ndt7`, ADR-0002) | BigQuery. M-Lab pays for queries once you join M-Lab Discuss | Daily | Python → Parquet → ADLS, one query per day (≈3.2 GB scanned). Re-pull recent days for late rows | `fct_speed_test` (one row per test, download or upload) |
| 2 | **ISED Spectrum Licence Site Data** (`Site_Data_Extract_FX.zip`) | Public HTTPS download | Monthly | Download, checksum, skip if unchanged | `snp_ised_sites` → `dim_site`, `fct_site_monthly` |
| 3 | **Ookla open data** (fixed and mobile tiles) | Public S3 over HTTPS, no account | Quarterly | ADF HTTP copy, one file per type per quarter | `fct_tile_performance_quarterly` |
| 4 | **National Broadband Data** (ISED, open.canada.ca) | Public download | About yearly | One-off load, re-check yearly | `fct_coverage_hex` (claimed coverage) |
| 5 | **StatCan 2021 Census** (CSD boundaries and population) | Public download | Static | One-off | `dim_geography` |
| 6 | *Stretch:* OpenCelliD (MCC 302) | Free API key, 1 download/day | Daily | Only if ahead of schedule | Crowdsourced cell IDs vs licensed sites |

---

## 4. Data model

### 4.1 The hard parts (these become your interview stories)

1. **Four grains in one model:** per-test (daily), per-site (monthly snapshot), per-tile (quarterly) and per-hexagon (yearly). Each fact stays at its own grain, marts join at a shared grain (CSD × period), and nothing is double-counted.
2. **Geography conformance** (ADR-0003): the sources mix points (tests, sites), Ookla's ~610 m square tiles and ISED's ~25 km² hexagons. The approach:
   - fix the CSD shapes in silver (`make_valid`; no simplification)
   - match each distinct point, or tile/hexagon centre, to the CSD polygon it falls in (point-in-polygon)
   - H3 is for display only (hexagon maps), not for assigning CSDs
   - Edge cases: points that match no CSD (water, the coast), points on a border, hexagons that straddle CSDs.
3. **Operator entity resolution with SCD2 history:**
   - M-Lab gives ASNs and AS names, ISED gives licensee legal names, and OpenCelliD gives MNCs.
   - All of them map to one `dim_operator` with parent-company history (Shaw → Rogers, Freedom → Vidéotron, both 2023).
4. **Time zones:** tests are stored in UTC, but "peak hour" means local time. Canada has six time zones. Newfoundland is offset by half an hour, and most of Saskatchewan doesn't change for daylight saving. Map province → IANA zone, and unit-test the conversion.
5. **An unstable upstream:** M-Lab views have changed and broken queries before (July 2025). Use source freshness checks, contracts on staging, and fail-loud schema checks.
6. **Crowdsourced bias:** tests over-represent people having problems. Use minimum sample-size thresholds, device weighting for Ookla, and state the caveat in the findings.
7. **Location precision:** M-Lab locations come from IP geolocation, accurate to about city level. Analyse M-Lab at CSD level, never at fine H3.

### 4.2 Seeds (curated by you, in Git)

| Seed | Purpose |
|---|---|
| `operator_history.csv` | operator → parent company, `valid_from`, `valid_to` (source for `dim_operator` SCD2) |
| `operator_asn_map.csv` | ASN → operator (start with the 15–20 biggest Canadian ASNs; test the unmapped share) |
| `operator_licensee_map.csv` | ISED licensee name pattern → operator |
| `frequency_bands.csv` | band name, low/high MHz, typical use (e.g. 600, 700, 3500, 3800 MHz) |
| `province_timezones.csv` | province code → IANA time zone |

### 4.3 Dimensions

| Model | Grain | Built from | Notes |
|---|---|---|---|
| `dim_date` | 1 row per day | `dbt_utils.date_spine` | |
| `dim_time_band` | 1 row per local hour (0–23) | seed or inline | `is_peak` = 19:00–22:59 local (document the choice in an ADR) |
| `dim_geography` | 1 row per 2021 CSD | StatCan boundaries + population | Province, census division, population, density, rural/urban flag, time zone |
| `dim_operator` | 1 row per operator version (SCD2) | `operator_history` seed | `valid_from`, `valid_to`, `is_current` |
| `dim_site` | 1 row per site version (SCD2) | snapshot `snp_ised_sites` | Licensee → operator, band, structure type, lat/long, H3, CSD |
| `dim_frequency_band` | 1 row per band | seed | |

### 4.4 Facts

| Model | Grain | Materialization | Key details |
|---|---|---|---|
| `fct_speed_test` | 1 row per M-Lab test (download or upload) | incremental `merge`, `unique_key=test_id`, 3-day lookback on `test_date` | `direction`, throughput, min RTT, loss (downloads only; NULL for uploads). Only tests with `is_valid_test` (M-Lab's `IsValidBest`, rebuilt in staging; ADR-0002). FKs: date, local hour, CSD, operator (as of test date) |
| `fct_network_quality_daily` | date × CSD × operator × time band | incremental `merge` | p50/p90 throughput, p50 RTT, mean loss, test count, `is_low_sample` flag |
| `fct_tile_performance_quarterly` | quarter × tile × type (fixed/mobile) | incremental `replace_where` on quarter | Device-weighted download, upload, latency. Tile centre → CSD (point-in-polygon) |
| `fct_site_monthly` | month × site | incremental (one partition per extract month) | Site counts by operator and band over time |
| `fct_coverage_hex` | hexagon × speed marker | table | Claimed availability (5/1 … 50/10) |

### 4.5 Analysis marts (with enforced contracts)

| Mart | Grain | Answers |
|---|---|---|
| `mart_isp_peak_hour_kqi` | province × operator × month × peak flag | Q2 |
| `mart_claimed_vs_measured` | CSD × quarter | Q1 |
| `mart_midband_density_vs_speed` | CSD × quarter | Q3 |
| `mart_rural_urban_gap` | province × quarter × rural flag | Q4 |

### 4.6 Snapshot

`snapshots/snp_ised_sites.yml` uses YAML snapshot config (dbt 1.9+) with `strategy: check`.
- **Unique key:** set it only after profiling the extract in Week 1. Expect a composite key; finding it is part of the story.
- **`check_cols`:** licensee, frequencies, bandwidth, structure type, coordinates.

### 4.7 Test plan

| Type | Examples |
|---|---|
| Generic | `unique` + `not_null` on every primary key; `relationships` on every fact FK; `accepted_values` on time band, tile type, speed markers |
| dbt-expectations | Throughput between 0 and 10,000 Mbps; RTT > 0; latitude/longitude inside Canada's bounding box; row count of each daily partition within an expected range |
| Singular (`tests/`) | No missing days in `fct_speed_test` after the backfill start; share of unmapped ASNs under 5% (`warn`) and under 15% (`error`); month-over-month site count change of no more than ±10% (catches a broken extract); each distinct coordinate maps to at most one CSD; share of points matching no CSD under a limit set after the first count (`warn`) |
| Source freshness | M-Lab: warn at 48 h, error at 96 h. ISED: warn at 40 days |
| Unit tests (dbt 1.8+) | UTC → local peak-hour logic, including Newfoundland and Saskatchewan; ASN → operator resolution at a date before and after an ownership change |
| Contracts | All `mart_*` models plus `fct_speed_test` |
| Python | `pytest` for each extractor (mocked HTTP and BigQuery), idempotency test, partition path test |

---

## 5. Repo layout

```
Analytics_Using_AI/canada-network-pulse/   # its own Git repo → GitHub: canada-network-pulse
├── README.md                           # public front page (architecture, findings, how to run)
├── CLAUDE.md                           # working rules for Claude Code
├── .gitignore  .env.example  .sqlfluff  .pre-commit-config.yaml  pyproject.toml  Makefile
├── docs/
│   ├── PROJECT_PLAN.md                 # this file
│   ├── DATA_SOURCES.md
│   ├── PROGRESS.md                     # status + session log
│   ├── FINDINGS.md                     # Week 5: the four answers, with numbers
│   ├── INTERVIEW_NOTES.md              # STAR stories as they happen
│   ├── decisions/                      # ADRs: 0001-azure-databricks-dbt.md, ...
│   └── img/                            # architecture, lineage, dashboard screenshots
├── infra/terraform/
│   ├── providers.tf  main.tf  variables.tf  outputs.tf  dev.tfvars
│   └── modules/  storage/  keyvault/  function_app/  databricks_workspace/  unity_catalog/  data_factory/
├── ingestion/
│   ├── src/cnp_ingest/
│   │   ├── cli.py                      # backfills run locally: python -m cnp_ingest.cli mlab --start ... --end ...
│   │   ├── config.py  logging.py  adls.py   # shared writer: Parquet + run metadata + manifest
│   │   ├── sources/  mlab.py  ised.py  statcan.py  broadband.py  (opencellid.py)
│   │   └── sql/mlab_ndt7_canada.sql
│   ├── function_app/                   # Azure Functions (Python v2 model): timer triggers call the same package
│   │   ├── function_app.py  host.json  requirements.txt  local.settings.example.json
│   ├── adf/                            # Ookla HTTP-copy pipeline JSON (if not in Terraform)
│   └── tests/
├── databricks/
│   ├── databricks.yml                  # Asset Bundle: targets dev/ci
│   ├── resources/  jobs.yml
│   └── src/bronze/  autoloader_mlab.py  autoloader_ised.py  autoloader_ookla.py  autoloader_static.py
├── dbt/
│   ├── dbt_project.yml  packages.yml  profiles.example.yml  selectors.yml
│   ├── models/
│   │   ├── staging/      mlab/  ised/  ookla/  nbd/  statcan/      # _<src>__sources.yml, stg_<src>__<entity>.sql
│   │   ├── intermediate/ geo/  operators/  network/                 # int_geo__csd_shapes, int_mlab__tests_geocoded, ...
│   │   └── marts/        core/  network_quality/  coverage/         # dim_*, fct_*, mart_*
│   ├── snapshots/  snp_ised_sites.yml
│   ├── seeds/      operator_history.csv  operator_asn_map.csv  operator_licensee_map.csv  frequency_bands.csv  province_timezones.csv
│   ├── macros/     generate_schema_name.sql  h3_helpers.sql
│   ├── tests/      singular tests
│   └── analyses/
├── analysis/                           # notebooks / SQL behind FINDINGS.md
├── reports/                            # Power BI .pbix + exported PNGs
└── .github/workflows/  ci.yml  deploy.yml  terraform-plan.yml
```

---

## 6. Timeline

| Week | Dates | Theme | Hours | Milestone |
|---|---|---|---|---|
| 0 | Fri Dec 11 – Sun Dec 13 | Accounts and access | 3–4 | M-Lab access confirmed, repo on GitHub |
| 1 | Mon Dec 14 – Sun Dec 20 | Azure foundation + ingestion | 10–12 | 12 months of data in ADLS |
| 2 | Mon Dec 21 – Sun Dec 27 | Databricks + bronze *(holiday week, lighter)* | 6–8 | Bronze loads incrementally |
| 3 | Mon Dec 28 – Sun Jan 3 | dbt core models | 10–12 | **MVP: start linking in applications** |
| 4 | Mon Jan 4 – Sun Jan 10 | Ookla + broadband map | 10–12 | All sources modelled |
| 5 | Mon Jan 11 – Sun Jan 17 | Marts, findings, orchestration | 10–12 | Findings written; daily job unattended |
| 6 | Mon Jan 18 – Sun Jan 24 | CI/CD, docs, polish | 10 | **Portfolio-ready** |

**Buffer rule:** if a week slips, cut from the end of the stretch list (§9) first, never from tests or docs.

---

## 7. Weekly action plans

### Week 0: Accounts and access (Dec 11–13)
**Goal:** remove every blocker that depends on other people before building starts.

- [x] Join the **M-Lab Discuss** Google group with your Google account. *(done Dec 10; it's the second signed-in Google account, so use `&authuser=1` in console URLs)*
- [x] In the BigQuery console, select project `measurement-lab` and run a test query on `ndt.ndt7_union`. Filter the `date` partition column to one day and `client.Geo.CountryCode = 'CA'`. Save the schema (column list) to `docs/img/mlab_schema.png` or a text file. *(done Dec 12; schema in `docs/mlab_schema.csv`; compared with `ndt.ndt7` and switched to it, see `DATA_SOURCES.md`)*
- [x] Create a small GCP project and a service account. **Email support@measurementlab.net** asking them to add the service account to M-Lab Discuss. Do this now; it's manual and may take days.
- [x] In this folder (`Analytics_Using_AI\canada-network-pulse`), run `git init`, create a public GitHub repo `canada-network-pulse`, and push the docs.
- [x] Check local tools: Python 3.11+, Git, Azure CLI, Terraform, Databricks CLI, Azure Functions Core Tools, `dbt-databricks`, `pre-commit`.
- [x] ~~Don't create the Azure account yet.~~ *(Dec 12: the free trial was already used on the existing account, so the project runs on pay-as-you-go with a USD 60 budget; see §8.)*

**Done when:** a Canada test query returns rows, the M-Lab service-account email is sent, and the repo is live.

### Week 1: Azure foundation + ingestion (Dec 14–20)
**Goal:** raw data for three sources lands in ADLS reproducibly.

- [X] Upgrade the **existing** Azure account to pay-as-you-go. Open the **Free services** page and note in §8 which 12-month free services are still active and when they end. **Before creating any resource**, set a **USD 60 budget** with alerts at 25%, 50%, 75% and 90%, on both actual and forecast spend.
- [X] Terraform (`infra/terraform`):
  - resource group
  - ADLS Gen2 with hierarchical namespace and containers `landing`, `uc-managed`
  - Key Vault
  - Function App (Python, consumption plan) with Application Insights
  - system-assigned managed identity with *Storage Blob Data Contributor* and *Key Vault Secrets User*
    -- Note: Flex consumption issue check known_issue.md
- [x] `cnp_ingest` package *(done Dec 21, PR #2: `paths.py`, `writer.py`, `landing.py`; 13 tests; smoke test on the real lake)*:
  - shared ADLS writer: Parquet with `_ingested_at`, `_source_uri` and `_run_id` columns, Hive-style partition paths, and a JSON manifest per run written **after** all data files succeed, to `landing/_manifests/<source>/<run_id>.json` (file list, row counts, date range). The manifest is the "extraction complete" signal for Databricks.
- [x] M-Lab query design *(done Dec 21; ADR-0002)*: `ndt.ndt7`, both directions in one query, M-Lab's quality flags rebuilt from raw columns, no IPs landed; ≈3.2 GB per day. Final SQL in `DATA_SOURCES.md`.
- [x] M-Lab extractor (branch `feat/ingest-mlab`) *(done Dec 22: 365 days landed, 2025-12-01 → 2026-11-30, 60,654,734 rows, 2.93 GB Parquet; see PROGRESS)*:
  - laptop login: `gcloud auth application-default login` *(done Dec 21)*; `google-cloud-bigquery` added to the package dependencies
  - SQL in `sql/mlab_ndt7_canada.sql`, shipped as package data; the date is a query parameter (`@run_date`)
  - `mlab.py`: **one query per day** (same bytes as monthly chunks, less memory, simpler retries), `maximum_bytes_billed` = 10 GB, `to_arrow(create_bqstorage_client=False)`, then `land_tables()` to `mlab/ndt7/test_date=…/`
  - runs as the `measurement-lab` project
  - tests with a fake BigQuery client
  - land one real day and check it (≈111k downloads + ≈81k uploads for 2026-12-01), then the CLI backfill of **12 months** (≈1.2 TB scanned on M-Lab's bill, so run it once), from your laptop
- [x] ISED extractor (branch `feat/ingest-ised`, ADR-0008): `ised.py` + `cli.py ised` *(done Dec 22: extract 2026-12-01 landed, 2,201,523 rows + 944 rejected; see PROGRESS)*
  - HEAD `Site_Data_Extract_FX.zip`; skip if `ETag` + `Last-Modified` match the latest manifest; download; skip if the SHA-256 matches
  - stream the CSV from inside the ZIP into Parquet (every column as text, BOM and `*` removed from names, contact columns never read)
  - quarantine invalid CSV rows (contact fields blanked); fail if more than 1% are invalid
  - land `ised/site_data/extract_date=YYYY-MM-DD/part-0000.parquet` (date from `Last-Modified`), `site_data_rejected/…/rejected.csv`, `site_data_archive/…/Site_Data_Extract_FX.zip`, then the manifest (`etag`, `last_modified`, `sha256`, `rejected_rows`, original header)
  - `Landing` gains `upload_file`, `list_paths`, `read`; `build_manifest` gains `extra`
  - tests with a fixture ZIP that reproduces the real quirks; then a local parse of the real file, `--dry-run`, and one real landing (expect 2,201,523 rows, 944 rejected)
- [x] **Profile the ISED extract** *(done Dec 22 on the laptop: file facts, 944 invalid rows, null rates, value counts; see DATA_SOURCES §2)*. The key, site counts and band checks move to SQL on bronze (Week 2).
- [x] StatCan: one-off load of the CSD boundary file (as published: geometry as WKB in EPSG:3347, invalid shapes included; ADR-0003) and population estimates (table 17-10-0155-01, all years 2001–2025; 2025 chosen in staging). *(done Dec 22: `statcan.py` + `cli.py statcan` from local files; 5,161 CSDs and 130,025 population rows landed; see PROGRESS)*
- [x] `pytest` for all three extractors (mocked). *(done Dec 22: M-Lab, ISED, StatCan; 65 tests)*
- [x] ~~ADR-0001~~ *(written Dec 21)*. ~~ADR-0002~~ *(written Dec 21: source table, quality flags and cost)*. ~~ADR-0006~~ *Terraform remote state in Azure Storage (Accepted Dec 15)*.

**Done when:** `terraform apply` from scratch recreates everything; ADLS holds 12 months of M-Lab Canada tests, the current ISED extract and the CSD geography; tests pass.
**Career action:** none yet. Keep applying as normal.

### Week 2: Databricks + bronze (Dec 21–27, holiday week)
**Goal:** every landed file becomes a bronze Delta table, incrementally and idempotently.

- [ ] **Networking and cost check, before writing or applying any workspace Terraform (about 30 min).** The NAT gateway is created *with the workspace*, not when ADLS gets connected, and it bills hourly from creation even if no cluster ever runs. Classic cluster VMs without public IPs send **all** outbound traffic through it (control plane, libraries, ADLS); serverless compute doesn't use it.
  - do this only after the M-Lab backfill has landed in ADLS, so the 14 free DBU days go to bronze and dbt
  - read Microsoft's *What's coming* page and the *Secure cluster connectivity* page. Is `enableNoPublicIp = false` (Terraform: `no_public_ip = false`) still accepted for **new** workspaces? Is the Databricks-managed VNet still allowed? Databricks has announced plans to retire both.
  - if the docs still allow it, review the `terraform plan` with `no_public_ip = false`, then `apply`. A clean `plan` doesn't prove Azure will accept the setting; a rejection would normally show up only during `apply`.
  - if the docs rule it out, or `apply` rejects it: accept the NAT gateway (about USD 1/day) but keep the workspace **short-lived**. Create it only when the data is ready, do bronze + dbt in about 2 weeks, record the demo, then `terraform destroy`. Recreate it with `terraform apply` for live demos.
  - record what you found and what you chose in ADR-0005
- [ ] Terraform the **Azure Databricks workspace**. Use the Trial tier (14 days of free DBUs) if your subscription is still offered it; otherwise use Premium, which Unity Catalog needs. Start it this week so any free period covers Weeks 2–3.
  - if the check above allows it, set `custom_parameters { no_public_ip = false }` so Azure doesn't create a **NAT gateway**, which bills about USD 1/day even when idle
  - after `apply`, open the managed resource group (`databricks-rg-…`) and confirm there is no NAT gateway
  - one single-node all-purpose cluster (e.g. `Standard_DS3_v2`) with **auto-terminate after 15 min**, used for notebooks and dbt
  - ADR-0005 *Keeping Azure Databricks under budget* (NAT gateway, cluster instead of SQL warehouse, paused schedules)
- [ ] Unity Catalog:
  - access connector (managed identity)
  - storage credential and external location on `landing`
  - catalog `cnp_dev`
  - schemas
- [ ] Auto Loader notebooks for M-Lab, ISED and StatCan:
  - `cloudFiles` with schema hints and `_rescued_data`
  - **M-Lab: `cloudFiles.allowOverwrites = true`.** The daily re-pull overwrites the same landing path, and by default Auto Loader skips a path it has already loaded, so late-arriving rows would never reach bronze. With it on, the changed file is read again; bronze keeps every run (told apart by `_run_id`), and staging keeps the newest row per `test_id`. Check the Databricks docs for this option's caveats first.
  - `_metadata.file_path` → `_source_file`
  - `trigger(availableNow=True)` with one checkpoint per table
- [ ] Asset Bundle (`databricks.yml`, `resources/jobs.yml`) with a `bronze` job. Deploy with `databricks bundle deploy` and run it.
- [ ] Idempotency checks:
  - re-run the **bronze job** with no new files → 0 new rows
  - re-run the **extractor** for one day, then the bronze job → that day's rows are added again with a new `_run_id`, and staging still has one row per `test_id`

**Done when:** the bronze job loads everything; a second run with no new files is a no-op; each bronze table holds at least the rows in its current landing files (more where a file was overwritten by a re-pull).

### Week 3: dbt core models = MVP (Dec 28 – Jan 3)
**Goal:** a working, tested dimensional model for M-Lab + ISED + geography.

- [ ] `dbt init`:
  - profile using env vars (`DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, `DATABRICKS_TOKEN`) and catalog `cnp_dev`; `DATABRICKS_HTTP_PATH` points to the **single-node cluster**, not a SQL warehouse
  - practise new dbt patterns in **Databricks Free Edition** first, so paid cluster hours go to the real build
  - `packages.yml` with `dbt_utils` and `dbt_expectations`
  - `.sqlfluff` with the dbt templater
  - `generate_schema_name` macro
- [ ] Sources with freshness. Staging: `stg_mlab__speed_tests`, `stg_ised__sites`, `stg_statcan__csd`, `stg_statcan__population`.
  - `stg_mlab__speed_tests`: rename `id` → `test_id`; build `is_complete`, `is_small`, `is_short`, `is_long` from `final_snapshot_bytes` / `test_duration_ms` (limits 8192 bytes, 9 s, 60 s), then `is_valid_test` (M-Lab's `IsValidBest`) and `is_remote_server` (`server_country_code != 'CA'`); set `loss_rate` to NULL for uploads (the raw table fills it in, but M-Lab says it isn't meaningful); see ADR-0002
  - tests: `accepted_values` on `direction` (`download`, `upload`); `has_both_directions` is always false
- [ ] Seeds (§4.2). Research the ASN list and the ownership dates yourself, and cite where each came from in the seed's YAML.
- [ ] Intermediate: `int_geo__csd_shapes` (`make_valid`; check the runtime's spatial functions or use Shapely in a dbt Python model), `int_mlab__tests_geocoded`, `int_mlab__tests_localized` (time zones), `int_operators__asn_resolved`.
- [ ] Snapshot `snp_ised_sites`, using the key found in Week 1.
- [ ] Core marts: all dimensions in §4.3, plus `fct_speed_test` and `fct_network_quality_daily`.
- [ ] Tests from §4.7 for these models, including the two unit tests.
- [ ] Add a `dbt build` task to the bundle job after bronze. Use the native dbt task, or a notebook task that runs dbt.
- [ ] README v1: problem, architecture diagram, lineage screenshot, one chart (peak vs off-peak median throughput by operator).

**Done when:** `dbt build` is green end to end; the lineage graph looks clean; README v1 is pushed.
**Career actions (MVP):**
- Pin the repo on GitHub.
- Add a **P-07** entry to `EXPERIENCE_BANK.md` in the Resume folder.
- Start linking the repo in applications.
- Optional LinkedIn post: "what I learned resolving ASNs to Canadian operators".

**Note:** the Databricks trial ends around Jan 4. Before then, apply the cost settings in §8.

### Week 4: Ookla + broadband map (Jan 4–10)
**Goal:** all five sources modelled.

- [ ] Data Factory, via Terraform or pipeline JSON:
  - HTTP linked service (anonymous) to `https://ookla-open-data.s3.amazonaws.com`
  - parameterized pipeline with a ForEach over type × quarter, doing a binary copy into `landing/ookla/type=…/year=…/quarter=…/`
  - backfill 8 quarters
- [ ] National Broadband Data: one-off Python download of the hexagon coverage CSVs and geometry.
- [ ] Bronze for Ookla, filtered to Canada's bounding box early to cut volume, and for the NBD files.
- [ ] dbt models:
  - `stg_ookla__tiles` and `stg_nbd__coverage_hex`
  - `int_ookla__tiles_geocoded` (tile centre → CSD, point-in-polygon)
  - `fct_tile_performance_quarterly` (`replace_where` on quarter)
  - `fct_coverage_hex`
  - `fct_site_monthly`
- [ ] Tests for all of the above.
- [ ] ~~ADR-0003~~ *(decided Dec 22: point-in-polygon to CSD)*. Decide NBD hexagon centre vs area-weighted overlay when profiling NBD.

**Done when:** every source shows in the lineage graph and `dbt build` is green.

### Week 5: Marts, findings, orchestration (Jan 11–17)
**Goal:** answer the four questions and let the pipeline run itself.

- [ ] Build the four `mart_*` models with enforced contracts.
- [ ] Bundle job (orchestration, ADR-0007):
  - tasks: bronze → `dbt build` → `dbt source freshness`, on job compute, with task dependencies and retries
  - **trigger: file arrival** on the `landing/_manifests/` path (Unity Catalog external location), so the job starts when an extractor (Function or ADF) finishes, not at a guessed time. Verify the trigger's current requirements and limits in the Databricks docs first.
  - `pause_status: PAUSED` by default; unpaused only for the 3-day unattended run and for demos
  - safety net: `dbt source freshness` fails the job if a source hasn't arrived on time
  - email on failure
- [ ] **Before deploying any Function code: resolve the `AzureWebJobsStorage` known issue** (see §11 and `infra/terraform/KNOWN_ISSUES.md`). Run `terraform init -upgrade` and check whether the azurerm fix (PR #29099; issues #30732, #33211) is released. Then re-run `az functionapp config appsettings list` and confirm there is **no** plain `AzureWebJobsStorage` setting. If not fixed: delete it after apply (option B), or move the Function App to the `azapi` provider (option C, a new tool, so decide together).
- [ ] Azure Function timers: M-Lab daily, ISED monthly on the 3rd. **First measure how late M-Lab rows arrive** (land the same day on day +1 and day +3 and compare the row counts), then set the re-pull window. Each extra day re-pulled scans another ≈3.2 GB on M-Lab's bill (ADR-0002).
- [ ] Power BI Desktop report connected to the single-node cluster (import mode, so the cluster can stop after refresh), with 4 pages, one per question. Export PNGs to `reports/`.
- [ ] `docs/FINDINGS.md`: each question → the answer with real numbers → the caveat → one chart.
- [ ] ADR-0004 *Peak-hour definition and time zones*.
- [ ] ADR-0007 *Event-driven orchestration: manifest marker + file arrival trigger*.

**Done when:** the job has run 3 days in a row without you touching it, and `FINDINGS.md` has four answered questions.

### Week 6: CI/CD, docs, polish (Jan 18–24)
**Goal:** a repo a hiring manager can understand in 2 minutes.

- [ ] `ci.yml`, on pull request:
  - `ruff` + `pytest`
  - `sqlfluff lint`
  - **slim CI**: `dbt build --select state:modified+ --defer`, comparing against the production manifest, in the `cnp_ci` catalog
- [ ] `deploy.yml`, on merge to `main`: `databricks bundle deploy`, plus dbt docs → GitHub Pages.
- [ ] `terraform-plan.yml`: runs `terraform plan` on changes to `infra/`.
- [ ] Pre-commit hooks.
- [ ] Final README:
  - 30-second summary
  - architecture
  - how to run
  - model diagram
  - test count
  - findings
  - ADR list
  - cost notes
  - attribution
  - a 3-minute demo video link
- [ ] `docs/INTERVIEW_NOTES.md`: 5 STAR stories, drawn from §4.1.
- [ ] Cost wind-down: pause schedules, keep ADLS, and `terraform destroy` the workspace if you're not demoing.

**Done when:** the Definition of Done (§10) is all checked.
**Career actions:**
- Final resume bullets in the AE, DA and telecom masters.
- Add the project to LinkedIn Featured.
- Update the experience bank entry with real numbers.

---

## 8. Accounts and cost plan

| Item | Plan |
|---|---|
| **GCP / M-Lab** | Run queries *as* the `measurement-lab` project after joining M-Lab Discuss, so M-Lab pays. **Never** save results to BigQuery tables in your own project, and always filter on the `date` partition column. |
| **Azure account** | The existing account's free trial ($200 credit) is already used, so the project runs on **pay-as-you-go** with a **total budget of about USD 60**. Budget alerts at 25/50/75/90% (actual + forecast) are set before any resource is created. Always-free services (Functions 1M requests, Data Factory low-frequency activities, Cost Management) apply; 12-month free services (Key Vault, Blob 5 GB) apply only if still within 12 months of the original sign-up: *Free services page (checked 2026-12-22): 12-month free services are active; end date ________. Actual spend to 2026-12-22: USD 0.03, all on the data lake (cause not checked: possibly transactions, or ADLS Gen2 not covered by the free blob offer).* |
| **Estimated spend** (rough, list prices) | Storage, Key Vault, Functions, Data Factory: about USD 0–5. Azure Databricks (VMs + DBUs): about USD 30–40. Total target: under USD 60. Check real numbers in Cost Management. |
| **Databricks** | Azure Databricks workspace (Trial tier if offered, otherwise Premium), starting about Dec 21. `no_public_ip = false` so no NAT gateway is created. One single-node cluster with auto-terminate at 15 min for notebooks, dbt and Power BI. **No SQL warehouse** by default (serverless 2X-Small is about USD 2.80/hour). Scheduled jobs use job compute. **Databricks Free Edition** is the free sandbox for practising SQL, Spark and dbt; it can't read your own ADLS, so it is not used for the real pipeline. |
| **Guardrails** | Everything is built to run unattended (timers, scheduled job), but kept **off when not working**: bundle schedule `PAUSED`, Function timers disabled in the portal when not needed, cluster auto-terminates. Unpause only for the Week 5 three-day unattended run and demos. Check Cost Management **every 2–3 days in Weeks 2–3**, weekly after. Ask before creating anything new that costs money. |
| **After Jan 24** | Keep ADLS and the code. Destroy or stop compute. Record the demo video before tearing down. |

---

## 9. Stretch list (only if ahead; cut in this order)

1. OpenCelliD (MCC 302) vs ISED licensed sites: crowdsourced vs official network footprint.
1b. One master orchestrator over everything: an ADF pipeline that calls the extract Function, waits, then runs the Databricks job, replacing the separate timers + file trigger. Compare it with ADR-0007 in a new ADR.
2. Switch `fct_speed_test` from merge + lookback to dbt **microbatch**, and write an ADR comparing the two.
3. Databricks AI/BI Genie space over the marts (natural-language Q&A), or reuse your LLM SQL agent on the gold layer.
4. Simple baseline: forecast next quarter's rural median speed per province.

---

## 10. Definition of Done (portfolio-ready)

- [ ] Fresh clone + README steps → pipeline runs (documented env vars, no hidden manual steps)
- [ ] `dbt build` green; ≥ 60 tests; every model documented; dbt docs on GitHub Pages
- [ ] CI runs on every PR; the main branch deploys
- [ ] 4 findings with real numbers and caveats
- [ ] ≥ 4 ADRs
- [ ] README with architecture, lineage, model diagram, screenshots, demo video
- [ ] No secrets in Git history (`git log -p | grep -i secret` is clean)
- [ ] Resume bullet uses only numbers that came from the project

---

## 11. Risks and fallbacks

| Risk | Fallback |
|---|---|
| M-Lab service-account approval is slow | Backfill and develop with your personal `gcloud auth` from the laptop CLI. Switch the Function to the service account when approved. |
| An M-Lab view or schema changes | Staging contract + freshness test fail loudly. Pin the column list in SQL, never `SELECT *`. |
| No clean natural key in the ISED extract | Composite key + a hash; document it in an ADR. It's a good story either way. |
| Holiday weeks eat time | Week 2 is deliberately light. Protect the Week 3 MVP by moving README polish to Week 6. |
| Cost creep | Guardrails in §8. Check Cost Management every 2–3 days in Weeks 2–3, then weekly. |
| Databricks rejects `no_public_ip = false` (secure cluster connectivity becoming mandatory) | Week 2 networking check before any workspace `apply`. Fallback: a short-lived workspace with the NAT gateway, destroyed after the demo and recreated with Terraform (ADR-0005). |
| Azure free trial already used (no $200 credit) | Pay-as-you-go with a USD 60 budget and the guardrails in §8. Decided Dec 12. |
| Hidden idle cost: Databricks NAT gateway (about USD 1/day) | `no_public_ip = false` on the workspace; check the managed resource group after `apply`. |
| Provider bug: `azurerm_function_app_flex_consumption` injects `AzureWebJobsStorage` with an empty key, which overrides the identity-based `AzureWebJobsStorage__accountName` (found Dec 17, 2026) | Nothing runs until code is deployed. Re-check in Week 5 before deploying code (see the Week 5 task and `infra/terraform/KNOWN_ISSUES.md`). |
| A cluster left running | Auto-terminate at 15 min on every cluster; budget alerts on forecast spend. |
| Budget runs out before Week 6 | Last-resort fallback: move compute to Databricks Free Edition with landing in UC volumes. This loses the ADLS / managed identity / Terraform-for-Databricks part of the story, so only if forced. |
| Too few tests in rural CSDs | `is_low_sample` flag; aggregate to census division; say so in the findings. |

---

## 12. Resume and interview outputs (fill in with real numbers in Week 6)

**Draft resume bullet (AE / DE master):**
> Built *Canada Network Pulse*, an Azure + Databricks lakehouse joining M-Lab, Ookla, ISED and StatCan data (**[N] M rows**). Modelled in dbt (staging → marts, SCD2 snapshots, incremental merge with late-data lookback, point-in-polygon geospatial conformance to census subdivisions) with **[N] tests**, slim CI in GitHub Actions and Terraform-managed infrastructure.

**Draft resume bullet (telecom / network analyst master):**
> Analysed peak-hour throughput and latency KQIs for Canadian ISPs from **[N]** crowdsourced tests and compared them against official 50/10 Mbps coverage claims, finding **[finding]** in **[N]** rural census subdivisions.

**Interview story bank** (write each in `docs/INTERVIEW_NOTES.md` as it happens):
1. Finding the ISED natural key (data profiling)
2. Mapping ASNs and licensees to operators with ownership history (entity resolution, SCD2)
3. Peak hour across six time zones (unit tests)
4. Designing for an upstream that changes (contracts, freshness)
5. Keeping a cloud project under budget (cost decisions)

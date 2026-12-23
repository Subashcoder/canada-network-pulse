# Interview Notes

STAR stories from real work on this project: **S**ituation → **T**ask → **A**ction → **R**esult.
Only facts and numbers that actually happened. Add a story when something interesting goes wrong or gets solved; polish the best five in Week 6.

---

## 1. Cutting BigQuery scan cost about 120× before building the pipeline
*Data engineering · cost awareness · measuring before deciding* (Dec 12, 2026)

- **S:** The plan used M-Lab's recommended view, `ndt.ndt7_union`. A one-day test query for Canada scanned **39.09 GB**. A 12-month backfill plus daily re-pulls would multiply that.
- **T:** Find out what drives the cost and whether a cheaper source gives the same data.
- **A:** Used free dry runs to compare costs. Selecting only 3 columns from `ndt7_union` still scanned **38.66 GB**, so the view itself, not my column choice, was the cost. The base view `ndt.ndt7` scanned **324 MB** for the same columns. Checked coverage: **192,541 vs 196,731** Canadian rows for the same day (about **2.1%** fewer). Checked `id` uniqueness in both: no duplicates, no NULLs.
- **R:** Switched to `ndt.ndt7`: about **120× less scanned** for a 2.1% coverage loss, documented as a known caveat in ADR-0002. `id` confirmed as the candidate primary key.

## 2. A misleading "SubscriptionNotFound" error
*Azure troubleshooting* (Dec 15, 2026)

- **S:** Bootstrapping Terraform remote state. The resource group was created, but creating a storage account in the **same subscription** failed with `SubscriptionNotFound`.
- **T:** Work out why a subscription that clearly exists was "not found".
- **A:** The resource group succeeding showed the subscription was fine, so the problem was specific to Storage. Checked the resource provider: `Microsoft.Storage` was **not registered** on the newly upgraded pay-as-you-go subscription. Registered it, and registered the other providers the project needs at the same time.
- **R:** Storage account created. Added provider registration, with a wait-until-registered loop, to the bootstrap script, so a fresh subscription works on the first run.

## 3. Git Bash rewriting an Azure resource ID
*Tooling · cross-platform* (Dec 15, 2026)

- **S:** `az role assignment create --scope $SA_ID` failed with `MissingSubscription`, although the variable held a valid resource ID.
- **T:** Find why a correct ID was rejected.
- **A:** Git Bash (MSYS) converts arguments that start with `/` into Windows paths before passing them to Windows programs, so `/subscriptions/...` became `C:/Program Files/Git/subscriptions/...`. Fixed it with `MSYS_NO_PATHCONV=1`.
- **R:** Role assigned. The fix is exported at the top of the bootstrap script. Also added `.gitattributes` (`*.sh eol=lf`) so the script keeps Linux line endings for CI.

## 4. Disabling storage keys, and proving it
*Security · least privilege · verification* (Dec 17, 2026)

- **S:** The ADLS Gen2 data lake would hold all raw data. Storage account keys work like master passwords and are a common source of leaks.
- **T:** Make Entra ID identities with roles the only way in, with no keys anywhere.
- **A:** In Terraform: `shared_access_key_enabled = false`, `storage_use_azuread = true` on the provider, and an explicit **Storage Blob Data Contributor** role assignment for my identity (subscription Owner alone doesn't grant data access). Then tested both paths: an upload with `--auth-mode login` worked; access with `--auth-mode key` failed with **`KeyBasedAuthenticationNotPermitted`**.
- **R:** The data lake is Entra-only, and the control is **verified**, not just configured. The same pattern applies to the Function App and Databricks (managed identities).

## 5. Terraform remote state, and why it lives outside the project
*Infrastructure as code · design decision* (Dec 15, 2026)

- **S:** Terraform needs a state file. Local state would be lost with the laptop, and Week 6 CI can't read it.
- **T:** Choose where state lives, and make it safe and reproducible.
- **A:** Remote `azurerm` backend in its **own resource group**, created once by a documented CLI bootstrap script: LRS, blob versioning, TLS 1.2, no public access, Entra ID authentication (`use_azuread_auth`). Recorded the trade-offs in ADR-0006.
- **R:** `terraform plan` shows "Acquiring/Releasing state lock" (locking works), and destroying the project can never delete its own state.

## 6. Verification caught a provider bug that `terraform plan` couldn't see
*Infrastructure as code · verification · working with upstream issues* (Dec 17, 2026)

- **S:** Deployed a Flex Consumption Function App with a managed identity and identity-based runtime storage (storage keys disabled). `terraform plan` reported "No changes".
- **T:** Confirm the security design works in the live app, not just in the code.
- **A:** Listed the live app settings. Found an extra `AzureWebJobsStorage` setting with an **empty account key**, injected by the azurerm provider. The runtime would use it ahead of the identity-based `AzureWebJobsStorage__accountName`. Traced it to open provider issues (#30732, #33211; fix pending in PR #29099), compared the reported workarounds, and documented the trade-offs in `infra/terraform/KNOWN_ISSUES.md`.
- **R:** Caught weeks before code deployment, instead of as a silently failing timer. A Week 5 gate checks for the fix first, with two fallback options (delete the setting after apply, or the `azapi` provider). *Add the outcome in Week 5.*

## 7. Rebuilding M-Lab's quality filter at 1/13 of the cost
*Data engineering · data quality · cost measurement · validating shortcuts* (Dec 21, 2026)

- **S:** Raw M-Lab tests include failed, too-short and internal monitoring tests. M-Lab's cleaned views flag these, but querying the view that carries the flags cost **≈42.1 GB per day** for downloads alone, ≈15 TB for a 12-month backfill. The cheap raw table (`ndt.ndt7`) has no flags.
- **T:** Get the same quality filtering at a cost reasonable for M-Lab's shared quota.
- **A:**
  - Read the view's SQL in the BigQuery console. Every flag was computed from raw columns, and two were hard-coded `False`.
  - Measured each input column with free dry runs. Two were most of the cost: a long string used only for one flag (647 MB/day) and one field from a large nested array (634 MB/day).
  - Tested cheaper replacements against the exact rules on one day (111,089 tests), with the pass mark (< 0.1% disagreement) set before running. The throughput-based replacements **failed**: one missed 302 of 308 small tests, the other missed all 1,415 incomplete ones. The server-name replacement for the production flag **passed** (0 disagreements).
  - Kept the exact rule where the shortcut failed. Combined downloads and uploads into one query, so the shared columns are read once.
  - Computed the IP-based flags inside BigQuery, so no IP address reaches the lake.
- **R:** **3.2 GB per day for both directions**, about 13× cheaper than the view for downloads alone, with M-Lab's filter rebuilt and every deviation documented in ADR-0002. A shortcut that looked fine would have silently kept bad tests; measuring it first caught that.

## 8. A laptop went to sleep in the middle of a 12-month backfill
*Data engineering · idempotency · failure recovery · verification* (Dec 22, 2026)

- **S:** The M-Lab backfill lands 365 days, one BigQuery query per day (≈50 s each, ≈3.2 GB scanned each on M-Lab's quota). After about 5½ months, the laptop went to sleep and the run froze with no error in the log.
- **T:** Finish the year without re-querying the days already landed, and be sure no half-written day was left in the lake.
- **A:**
  - Read the end of the log: the last completed day was 2026-05-18, so 2026-05-19 was the day in progress.
  - The extractor writes each day's Parquet file first and its manifest (the "day is complete" signal) last. But `--skip-existing` only checks for the Parquet file, so a partly written day could have been skipped silently. Re-landed 2026-05-19 on its own; paths are deterministic and writes overwrite, so a rerun replaces any partial file.
  - Resumed the full range with `--skip-existing`: 170 days skipped without a query, 195 landed.
  - Checked the lake instead of trusting the log: 366 Parquet files (365 days + 1 earlier test day), 2.93 GB, and 366 manifests, exactly one per landed day. So the frozen run never wrote a manifest for 2026-05-19, and the downstream job would never have picked up a half day.
- **R:** All 365 days landed (60.7 million rows, 0 empty days) with one extra day of scanning instead of a restart (a restart would have re-scanned 170 days, ≈544 GB by the 3.2 GB/day dry-run estimate). The failure was real evidence for two design choices: manifest written last (ADR-0007) and idempotent, overwrite-only paths. Lesson recorded: a resume flag should check the completion marker, not just the data file.

## 9. A government CSV that isn't valid CSV
*Data engineering · profiling · data quality · privacy · failure recovery* (Dec 22, 2026)

- **S:** ISED publishes every licensed radio site in Canada as one ZIP (74.5 MB) holding a 1.29 GB CSV. The first read with Arrow crashed: "Expected 61 columns, got 63".
- **T:** Land the extract faithfully for bronze, without losing or corrupting rows silently, without keeping personal contact data, and in a way that a small monthly cloud Function can run.
- **A:**
  - Profiled before coding. A row-by-row count found 944 of 2,202,467 rows (0.043%) with 62–64 fields, and exactly 944 rows containing a quote character. A masked view of one bad row showed the cause: an address with commas, wrapped in quotes ISED didn't escape, so every later column shifted right.
  - Chose to quarantine rather than repair: guessing which commas belong to the address could corrupt data quietly. Bad rows go to a separate file, counted in the manifest; above 1% the run fails, because that would mean the format changed. The limit was set before seeing more data.
  - Never read the three contact columns (data minimization), and blanked them in quarantined rows.
  - Measured 1.42 GB in memory for a full read, so the extractor streams the CSV from inside the ZIP in 32 MB batches.
  - Change detection reads the latest manifest: HEAD request first (ETag, Last-Modified), then SHA-256 of the ZIP.
  - The first real run failed uploading the ZIP: the SDK sent 74.5 MB as one request and hit a write timeout. Because the manifest is written last, the next run saw "changed" and retried. Fixed by uploading in 4 MiB pieces.
- **R:** Extract 2026-12-01 landed: 2,201,523 rows (Parquet 67.9 MB from a 1.29 GB CSV) plus 944 quarantined rows, matching the profile exactly. A rerun downloads nothing. Recorded in ADR-0008.

## 10. A pass mark set before measuring, and what we did when it failed
*Geospatial · data modelling · experimental discipline · design decisions* (Dec 22, 2026)

- **S:** Every source (speed tests, cell sites, Ookla tiles, broadband hexagons) had to be matched to a 2021 census subdivision (CSD). The plan was an H3 polyfill: turn each CSD polygon into H3 resolution 7 cells, then look up each point's cell. StatCan's boundary file has 19,580,418 vertices (one CSD alone has 3,545,024), so the polyfill needed simplified shapes.
- **T:** Pick a simplification tolerance that doesn't distort any CSD, and decide how to judge "doesn't distort" before seeing the results.
- **A:**
  - Wrote the pass mark first: the largest tolerance where every CSD's area changes by less than 0.5%, with no empty or invalid shapes.
  - Probed 25, 50, 100 and 250 m on the laptop (12–16 minutes per pass). The total area barely moved (−0.0027% at 25 m), but the worst single CSD changed 13.153% at 25 m and 79% at 250 m. The smallest CSD is 0.0034 km² (roughly 60 m across if it were square), so even 25 m reshapes it.
  - Didn't loosen the pass mark to make a tolerance pass. Asked instead what the shapes were for: assigning a point to a CSD. Area change was the wrong measure for that, and the method itself had a gap: a CSD smaller than one H3 cell (~5.16 km²) can get no cell at all.
  - Switched to point-in-polygon: match each point (or tile/hexagon centre) to the CSD it falls in, against full-detail shapes, matching each distinct coordinate once. Kept H3 for maps only.
  - Kept bronze as published (invalid shapes included, original projection) and moved fixing the shapes (`make_valid`) to silver.
  - Applied the same rule to the analysis unit: choose CSD / census division / province from test counts, site counts and area, before looking at any speed figures (avoids the modifiable areal unit problem).
- **R:** ADR-0003 accepted with the measured evidence. The boundary file landed as published with no simplification step (5,161 CSDs; parsing takes 4 seconds instead of 12–16 minutes per simplification pass), and a whole class of edge cases (tiny CSDs with no cell, a fallback rule, simplification checks) disappeared from the plan.

---

## Smaller points (one-liners)

- **Check the units before comparing numbers:** the BigQuery console says "MB" but means MiB. The same query showed 324 in the console and 340 MB in Python. All recorded figures now come from Python dry runs in exact bytes.
- **Privacy by design:** client IPs are needed for two quality flags, so the flags are computed inside BigQuery and only the true/false values are landed.
- **A query's date is a parameter, plus a hard cap:** the extractor passes the date as a BigQuery query parameter and sets `maximum_bytes_billed`, so a query that loses its partition filter fails instead of scanning terabytes.

- **`plan` caught a bad name before anything was created:** Azure container names need 3–63 characters, so `uc` became `uc-managed`.
- **Server vs client fields:** grouping `server.Network.ASName` returned transit providers (Zayo, GTT, Cogent…), not Canadian ISPs. The user's ISP is in `client.Network.*`. Some Canadian clients test against overseas servers. *To check: share of tests, and whether to flag them (`is_remote_server`).*
- **Codes over names:** filter and join on `CountryCode` and ASN numbers, not names. Names change and have typos (one AS name started with a stray `"`).
- **Budget without a free trial:** USD 30/month budget with forecast alerts; designed to keep Azure Databricks under about USD 60 (no NAT gateway, single-node cluster instead of a SQL warehouse, paused schedules). *Add real spend numbers from Cost Management in Week 6.*
- **Scope honesty:** M-Lab measures user-side internet performance (integrity KPIs: throughput, latency, loss). It can't separate fixed from mobile and has no RAN KPIs (accessibility, retainability), which only operators have. Ookla's `type=mobile` tiles give the clean mobile view.

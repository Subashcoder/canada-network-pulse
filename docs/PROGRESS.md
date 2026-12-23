# Progress

## Status

| Week | Dates | Theme | Status |
|---|---|---|---|
| 0 | Dec 11–13 | Accounts and access |✅ Complete |
| 1 | Dec 14–20 | Azure foundation + ingestion | ✅ Complete (Dec 22) |
| 2 | Dec 21–27 | Databricks + bronze | ⬜ |
| 3 | Dec 28 – Jan 3 | dbt core models (MVP) | ⬜ |
| 4 | Jan 4–10 | Ookla + broadband map | ⬜ |
| 5 | Jan 11–17 | Marts, findings, orchestration | ⬜ |
| 6 | Jan 18–24 | CI/CD, docs, polish | ⬜ |

Legend: ⬜ not started · 🟨 in progress · ✅ done · ⛔ blocked

**Key dates to watch**
- Azure: pay-as-you-go, USD 60 budget (free trial already used). 12-month free services: active (Free services page, checked 2026-12-22); end date 2027-06-05
- Databricks trial (14 free DBU days) ends: ________
- M-Lab service account: email sent 2026-12-12 · **approved 2026-12-15**
- Azure budget: USD 30/month (billing-account scope), forecast + actual alerts
- Azure actual spend to 2026-12-22: **USD 0.03**, all on the data lake

## Blockers

*(none)*

Resolved:
- M-Lab service account approval (emailed 2026-12-12, approved 2026-12-15). Its JSON key goes **straight into Key Vault** when the extractor needs it, never into the repo folder.

Watch:
- **Databricks networking check (NAT gateway / `no_public_ip`) before the workspace `terraform apply`.** The NAT gateway comes with the workspace and bills from creation. See `PROJECT_PLAN.md`, Week 2, first task.
- Known provider issue on the Flex Function App (`infra/terraform/KNOWN_ISSUES.md` #1). Not blocking now; a **Week 5 gate before deploying Function code**.

## Session log

Newest first. One line per session: date · what changed · what's next.

- 2026-12-22 · **Week 1 closed.** StatCan PR #5 merged. Free services page: 12-month free services active (end date still to record). Azure spend so far USD 0.03, all data lake. ADR line ticked (0001, 0002, 0006 written). Lake now holds M-Lab (12 months), ISED (extract 2026-12-01) and StatCan geography. Next: Week 2, starting with the Databricks networking check (NAT gateway / `no_public_ip`) before the workspace `terraform apply`.
- 2026-12-22 · StatCan probed and landed. **Probes:** 5,161 CSDs (key `CSDUID`/`DGUID` unique), EPSG:3347, 19,580,418 vertices, 54 invalid shapes (ring self-intersection; `make_valid` fixes all, +0.000000% area); simplification failed the pre-set pass mark at every tolerance (worst CSD 13.153% at 25 m), so **ADR-0003 accepted: point-in-polygon to CSD, H3 for display only, no simplification**. Population table 17-10-0155-01: 130,025 rows (5,201 geographies × 2001–2025), all 5,161 CSDs match; `..` = not available (816 rows, all empty); 6 N.W.T. unorganized regions never have an estimate; 2025 is preliminary (note 4). **Extractor** (`statcan.py` + `cli.py statcan`, local files because StatCan blocks scripted downloads; `geo` extra = pyogrio; 65 tests passing, ruff clean): SHA-256 vs earlier manifests → read and check → Parquet + original ZIP → manifest last; `_source_uri` = `local-upload:<file name>`. **Landed:** `csd_boundaries/census_year=2021` 5,161 rows (run `20261223T000031Z-67999afd`), `csd_population/ref_end_year=2025` 130,025 rows (run `20261223T000234Z-8c47b1b1`). Next: confirm the lake listing and a repeat dry run ("already landed"), PR for `feat/ingest-statcan`, then the §8 free-services note to close Week 1.
- 2026-12-22 · ISED extractor (ADR-0008, 45 tests passing, ruff clean): HEAD → latest-manifest check → download → SHA-256 → stream the CSV from inside the ZIP into Parquet (all text, BOM/`*` removed, contact columns never read) → quarantine invalid rows (contact fields blanked; fail above 1%) → Parquet, rejected, ZIP, manifest last. `Landing` gained `upload_file` / `list_paths` / `read`; `build_manifest` gained `extra`; `write_manifest` and `latest_manifest` shared with M-Lab. Profiled the extract first (DATA_SOURCES §2). Extract 2026-12-01 landed (run `20261222T190539Z-1f82e26a`): **2,201,523 rows, 944 rejected**, Parquet 67,916,618 bytes, rejected.csv 549,366 bytes, ZIP 74,547,317 bytes, one manifest. First run failed uploading the ZIP (SDK default 100 MiB piece → one 74.5 MB request → write timeout); no manifest was written, so the next run correctly saw "changed" and retried; fixed with 4 MiB chunks. A dry run after landing says "unchanged" · Next: PR `feat/ingest-ised` (squash), then StatCan CSD load and the §8 free-services note · Blocker: none
- 2026-12-22 · M-Lab 12-month backfill done with `cli.py` (8 tests, 27 passing in total): 2025-12-01 → 2026-11-30, **365 days, 0 empty**, 60,654,734 rows (59,418,264 from the backfill log for 358 days + 1,236,470 from the trial week 2025-12-01..07; provisional until a bronze `count(*)`), ≈166k/day. Lowest day 130,341 (2025-12-25), highest 226,519 (2026-11-12); weekends lower. Lake check (`az storage fs file list`): 366 Parquet files (365 + the 2026-12-01 test), 2,934,636,245 bytes (≈8.0 MB/day), 366 manifests, exactly one per landed day. The laptop slept mid-run: the frozen day (2026-05-19) wrote no manifest (manifest-last worked); re-landed it alone, then resumed with `--skip-existing` (170 skipped, 195 landed). Scan ≈3.2 GB/day by dry run (≈1.2 TB estimated, not measured). `CNP_LAKE_ACCOUNT` must be exported in each new shell · Next: ruff, commit, PR `feat/ingest-mlab` (squash), then the ISED extractor + profiling · Blocker: none
- 2026-12-21 · M-Lab extractor (`mlab.py` + SQL + 6 tests, 19 passing) and first real landing: 2026-12-01 → 192,541 tests (111,089 down / 81,452 up), 9.1 MB Parquet, ids unique, manifest written last (run `20261221T222610Z-2300d612`). Found that the raw table fills in upload `loss_rate` (M-Lab's view replaces it with NULL) → staging will set it to NULL. 2,080 tests have no final snapshot (1,415 down / 665 up) · Next: `cli.py` backfill 2025-12-01 → 2026-11-30 · Blocker: none
- 2026-12-21 · M-Lab query design finished (ADR-0002 accepted): M-Lab's extended view with quality flags would cost 42.1 GB/day; read its SQL, measured each column with dry runs, tested cheaper flag replacements (2 failed, 1 passed) → final query on raw ndt7, both directions, flags rebuilt, no IPs landed: 3.2 GB/day (≈1.2 TB backfill). gcloud ADC login works. DATA_SOURCES, INTERVIEW_NOTES (story 7) and plan updated · Next: `mlab.py` + SQL file + tests (branch `feat/ingest-mlab`) · Blocker: none
- 2026-12-21 · `cnp_ingest` package merged (PR #2, squash): `paths.py` (deterministic Hive-style landing paths, sortable run IDs), `writer.py` (lineage columns `_ingested_at` / `_source_uri` / `_run_id`, Parquet, manifest that refuses an empty run), `landing.py` (ADLS Gen2 upload with `DefaultAzureCredential`, data first and manifest last); 13 tests, ruff clean. Smoke test on the real lake confirmed the manifest lands after the data. Measured the lineage columns at about 0.04% extra on a 192k-row Parquet file. Found that Auto Loader skips overwritten files by default, so the M-Lab re-pull would lose late rows → `allowOverwrites` added to Week 2 · Next: M-Lab extractor + 12-month backfill (branch `feat/ingest-mlab`) · Blocker: none
- 2026-12-17 · Terraform foundation finished on `feat/terraform-foundation` (PR #1): ADLS Gen2 lake `stcnpdevlakezc1a` (containers `landing`, `uc-managed`; keys disabled, verified: Entra write OK, key auth rejected), Key Vault `kv-cnp-dev-zc1a` (RBAC, 7-day soft delete), Log Analytics + App Insights (0.5 GB/day cap, 30-day retention), Flex Consumption Function App `func-cnp-dev-zc1a` (Python 3.11, system-assigned identity with 3 single-resource roles); `terraform plan` = no drift. Found a provider bug injecting a key-based `AzureWebJobsStorage` setting → KNOWN_ISSUES #1 + Week 5 gate. Planned event-driven orchestration (manifest written last + Databricks file arrival trigger, ADR-0007 starter). INTERVIEW_NOTES created (6 stories) · Next: review + squash merge PR #1, then `cnp_ingest` package (ADLS writer + manifest) · Blocker: none
- 2026-12-15 · Upgraded the existing Azure account to pay-as-you-go (free trial already used), USD 30/month budget; `az login --tenant` needed for MFA. GitHub Flow convention added to CLAUDE.md, branch `feat/terraform-foundation`. Bootstrapped Terraform remote state (`rg-cnp-tfstate` / `stcnptfstate7k2q`, script in `infra/bootstrap/`); hit and fixed unregistered `Microsoft.Storage`, Git Bash path conversion, and tag syntax; ADR-0006 accepted. Terraform scaffold + `rg-cnp-dev` applied. M-Lab service account approved · Next: ADLS Gen2, Key Vault, monitoring, Function App
- 2026-12-12 · Compared ndt7_union vs ndt7 for one day of CA tests (39.09 GB vs 324 MB scanned, 196,731 vs 192,541 rows, 2.1% gap) → chose ndt.ndt7, ADR-0002 drafted; `id` confirmed unique (candidate PK); schema saved to docs/mlab_schema.csv; GCP project + service account created and M-Lab emailed; repo live on GitHub; Azure CLI, Terraform, Databricks CLI, Func Core Tools installed · Next: Week 1, create Azure account (Mon Dec 14) · Blocker: waiting on M-Lab SA approval
- 2026-12-11 · Joined M-Lab Discuss (second Google account → `authuser=1`); queries now run as `measurement-lab`. Learned `ndt7_union` requires a `date` partition filter; docs updated · Next: run the Canada test query with `date`, save the schema, record bytes processed, create service account + email M-Lab
- 2026-12-10 · Plan, data sources, CLAUDE.md and README skeleton written · Next: Week 0 tasks (M-Lab Discuss, first query, service-account email, GitHub repo)
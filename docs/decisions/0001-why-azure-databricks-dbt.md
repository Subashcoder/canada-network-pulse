# ADR-0001: Why Azure + Databricks + dbt

**Status:** Accepted
**Date:** 2026-12-21 (the choice was made with the plan on Dec 10; written up after the Week 1 build)

## Context

The project must:
- land five public sources with different shapes and refresh rates: M-Lab (BigQuery, daily, one row per test), ISED site data (ZIP, about monthly), Ookla tiles (Parquet on S3, quarterly), National Broadband Data (CSV, about yearly) and StatCan census geography (one-off)
- model them into tested facts and dimensions that answer four questions (claimed vs measured speed, peak-hour KQIs by ISP, spectrum deployment vs experience, the rural–urban gap)
- run unattended: extract → load → transform → test, triggered when new data lands

It exists to close resume gaps for **Canadian analytics engineer, data engineer and telecom network analyst roles**. The plan targets employers who run **Azure + Databricks** (banks, consultancies, telecoms). Specific gaps:
- a public, deep dbt project
- Databricks beyond the certificate: Unity Catalog, Auto Loader, Jobs, H3
- Azure engineering habits: Functions, Key Vault, managed identity, Data Factory, Terraform
- CI/CD and layered data quality

Constraints:
- **about USD 60 in total**, on a pay-as-you-go account (the free trial was already used)
- **6 weeks**, about 10–12 hours a week, one person
- a portfolio project, not production: the stack must be explainable in an interview, not just working

## Options

| | Learning and job-market fit | Cost | Effort |
|---|---|---|---|
| **1. Azure + Azure Databricks + dbt Core** | Matches the target employers' stack. Covers Unity Catalog, Auto Loader, Jobs and H3 on Databricks, plus Azure engineering (Functions, ADLS, Key Vault, managed identity, ADF) and Terraform. dbt is the industry-standard modelling and testing layer. | Databricks compute is the main risk; manageable with a single-node cluster, auto-termination and no SQL warehouse (ADR-0005) | Medium: three tools to wire together |
| 2. Microsoft Fabric or Synapse only | Azure-native, but it doesn't show Databricks, one of the main gaps. Fabric's dbt and Terraform support is less mature than Databricks'. | Capacity-based pricing is hard to keep inside USD 60 | Medium |
| 3. GCP: BigQuery + dbt | Natural for M-Lab, which already lives in BigQuery. But it shows neither Azure nor Databricks, and the target employers are mostly on Azure. | Queries in our own project bill us; M-Lab results must not be saved there (CLAUDE.md) | Low |
| 4. Local only: DuckDB + dbt | Fast and free; good for learning dbt. But no cloud, no identity and access, no orchestration, no infrastructure as code: none of the platform gaps get closed. | Free | Low |
| 5. Databricks Free Edition only | Free, real Databricks. But no Azure integration (ADLS, managed identity, Key Vault, Terraform for the workspace) and limited compute. | Free | Low |

## Decision

**Option 1: Azure + Azure Databricks + dbt Core**, with Databricks Free Edition (option 5) used alongside for practice, so paid cluster hours go to the real build.

The three strongest reasons:
1. **It matches the target jobs.** It's the stack of the employers the project is aimed at, so every component is something an interviewer there uses.
2. **It closes the most gaps at once:** platform engineering on Azure (identity, storage, secrets, Terraform), lakehouse engineering on Databricks (Unity Catalog, Auto Loader, Jobs), and analytics engineering in dbt (models, tests, contracts, snapshots).
3. **The budget risk can be controlled.** The cost sits almost entirely in Databricks compute, and ADR-0005 caps it: single-node cluster, auto-termination, no SQL warehouse, schedules paused when not in use.

dbt rather than Databricks notebooks or DLT for the transformations, because:
- **SQL models are portable**, and dbt is the skill most analytics engineer postings ask for
- tests, contracts, snapshots, source freshness and lineage come built in
- it runs on the same cluster through `dbt-databricks`, with no extra service

## Consequences

**Easier:**
- Unity Catalog gives one place for permissions, lineage and the `cnp_dev` / `cnp_ci` catalogs.
- Auto Loader handles incremental, idempotent loading of new landing files (bronze).
- Asset Bundles and a file arrival trigger give orchestration as code (ADR-0007).
- Terraform has mature providers for both (`azurerm`, `databricks`), so the whole platform can be rebuilt from code.
- Managed identities mean no storage keys or passwords anywhere (keys are disabled on the lake).

**Harder:**
- **Cost.** Databricks compute is the main spend and needs discipline (ADR-0005). A forgotten running cluster is the largest single budget risk.
- **Cross-cloud pull.** M-Lab lives in Google BigQuery, so the extractor needs a Google login on the laptop, later a service account whose key goes into Key Vault, and careful query design. The query scans about 3.2 GB per day on M-Lab's bill but lands only about 9 MB per day in ADLS, so data transfer between clouds stays small (ADR-0002).
- **More moving parts.** Three tools, two clouds and Terraform mean more to set up and more ways to break. One already showed up: an `azurerm` provider bug on Flex Consumption Function Apps (`infra/terraform/KNOWN_ISSUES.md`).
- **Networking limits.** The budget design avoids a NAT gateway, which depends on what Azure Databricks still allows when the workspace is created (checked before apply in Week 2).

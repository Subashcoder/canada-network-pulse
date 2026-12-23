# CLAUDE.md: Canada Network Pulse

Subash Rokka's portfolio project: an Azure + Databricks + dbt lakehouse on Canadian telecom data (M-Lab, ISED, Ookla, National Broadband Data, StatCan).

**Purpose:** close resume gaps for Canadian analytics engineer, data engineer and telecom network analyst roles.

Read these before doing anything:
- `docs/PROJECT_PLAN.md`: scope, architecture, data model, weekly tasks (§7), cost rules (§8)
- `docs/PROGRESS.md`: where we are, and the session log
- `docs/DATA_SOURCES.md`: URLs, access steps, quirks

## How we work together

0. **Subash implements; Claude guides.** Subash does every step (writing code, running commands and queries, creating resources), because doing it is the best way to learn. Claude's role: check the current state, suggest the next task, explain the steps and the why, review Subash's work, and answer questions. Don't write project code, run project commands or make changes unless Subash explicitly asks for that specific thing. Keeping `PROGRESS.md` and the §7 checkboxes up to date is fine when asked.
1. **Start of session:**
   - read `docs/PROGRESS.md`
   - find the current week and the next unchecked task in `PROJECT_PLAN.md` §7
   - say which task you'll do and wait for Subash to confirm
2. **Pace:** one task at a time, small commits, conventional commit messages (`feat(ingest): …`, `test(dbt): …`).
3. **End of session:**
   - tick finished boxes in `PROJECT_PLAN.md` §7
   - add a dated line to the log in `docs/PROGRESS.md`: what changed, what's next, any blocker
4. **Explain choices:** when a design choice isn't obvious, write a short ADR in `docs/decisions/NNNN-title.md` (context → options → decision → consequences). These become interview answers, so keep them in plain words.
5. **Interview stories:** when something interesting goes wrong or gets solved, add a STAR note to `docs/INTERVIEW_NOTES.md`.

## Ask Subash before

- creating, resizing or starting any paid cloud resource, or running `terraform apply` / `terraform destroy`
- running a BigQuery query without a `date` partition filter, or any query not billed to `measurement-lab`
- deleting data, rewriting Git history, or pushing to `main`
- adding a new tool or service that isn't in the plan

## Never

- Commit secrets. That includes `.env`, `local.settings.json`, GCP service-account JSON, tokens and storage keys. Use Key Vault, env vars or managed identity.
- Save M-Lab query results into BigQuery tables in our own GCP project (that bills us).
- Use `SELECT *` from upstream sources in ingestion or staging; pin column lists.
- Invent numbers for the README, findings or resume. Every figure must come from a query we actually ran.
- Describe this as production work. It is a portfolio project.

## Stack

- **Python 3.11+:** package `ingestion/src/cnp_ingest`; `ruff`, `pytest`, type hints; Azure Functions Python v2 model
- **Azure:**
  - ADLS Gen2: containers `landing`, `uc-managed` (Azure container names need 3–63 characters)
  - Key Vault (RBAC), Function App on **Flex Consumption** (FC1, system-assigned managed identity), Data Factory (Ookla HTTP copy)
  - Terraform (`azurerm`, `random`; `databricks` from Week 2) in `infra/terraform`; remote state in `rg-cnp-tfstate` (ADR-0006), bootstrapped by `infra/bootstrap/bootstrap-tfstate.sh`
  - Storage account keys are disabled: all access is Entra ID (`--auth-mode login`, managed identities)
  - **Before changing the Function App, read `infra/terraform/KNOWN_ISSUES.md`**
- **Azure Databricks:**
  - Unity Catalog: catalogs `cnp_dev`, `cnp_ci`; schemas `bronze`, `staging`, `intermediate`, `marts`, `snapshots`, `seeds`
  - Auto Loader with `availableNow`
  - Asset Bundle in `databricks/`
- **dbt Core + dbt-databricks:** packages `dbt_utils`, `dbt_expectations`; YAML snapshots (dbt 1.9+); unit tests (dbt 1.8+)
- **CI:** GitHub Actions (`ci.yml`, `deploy.yml`, `terraform-plan.yml`), `sqlfluff`, `pre-commit`
- **No Docker:** don't add Dockerfiles or docker-compose. Use Python venvs; for local Function timer tests use Azurite via `npm install -g azurite` (or the VS Code extension), or the real storage account.

## Conventions

- **Git (GitHub Flow):**
  - `main` always works; no direct commits to `main` (branch protection: PR required)
  - one task per branch, branched from an up-to-date `main`; name it `type/short-description`, using the commit types (`feat/`, `fix/`, `docs/`, `test/`, `ci/`, `chore/`, `refactor/`), lowercase with hyphens, e.g. `feat/terraform-foundation`
  - small commits with conventional messages (`feat(infra): …`)
  - push the branch, open a PR, review it, **squash merge**, delete the branch
  - commit or stash unrelated changes before switching branches, so each PR holds only its task

- **Landing paths:** `landing/<source>/<dataset>/<partition_col>=<value>/`.
- **Ingestion:**
  - every extractor is idempotent (re-running the same date gives the same files)
  - each run writes `_ingested_at`, `_source_uri` and `_run_id`, plus a JSON manifest written **last** to `landing/_manifests/<source>/<run_id>.json`; it is the completion marker that triggers the Databricks job (ADR-0007)
  - one package serves two entry points: `cli.py` (local backfills) and `function_app/` (timers)
- **dbt names:**
  - `stg_<source>__<entity>`, `int_<domain>__<description>`, `dim_<entity>`, `fct_<process>`, `mart_<question>`
  - YAML per folder: `_<source>__sources.yml`, `_<folder>__models.yml`
- **dbt tests:** every model has a primary key test (`unique` + `not_null`); every fact FK has a `relationships` test; `mart_*` models and `fct_speed_test` have enforced contracts.
- **Time:** timestamps are stored in UTC; local time is derived in `int_` models via the `province_timezones` seed.
- **Geography:** the shared grain is the 2021 census subdivision (CSD); points are matched to CSD polygons (point-in-polygon, ADR-0003); H3 is for display only.
- **SQL style:** follow `.sqlfluff` (lowercase keywords, trailing commas, explicit column lists).

## Commands (fill in as they're created)

```bash
# azure login (MFA is required: name the tenant)
az login --tenant <tenant-id>

# infra (from infra/terraform); review every plan before apply
terraform init                      # again after adding a provider or changing the backend
terraform fmt && terraform validate
terraform plan -out=main.tfplan
terraform apply main.tfplan
terraform plan                      # after apply: expect "No changes" (drift check)

# ingestion
python -m cnp_ingest.cli mlab --start 2025-12-01 --end 2025-12-31
python -m cnp_ingest.cli ised --dry-run       # then without --dry-run; lands only if changed
python -m cnp_ingest.cli statcan --boundaries "<boundary ZIP>" --population "<table ZIP>" --dry-run   # needs: pip install -e "ingestion[geo]"
pytest ingestion/tests

# databricks
databricks bundle validate && databricks bundle deploy -t dev
databricks bundle run bronze -t dev

# dbt (from dbt/)
dbt deps && dbt build
dbt source freshness
dbt docs generate
```

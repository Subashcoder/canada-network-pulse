# Progress

## Status

| Week | Dates | Theme | Status |
|---|---|---|---|
| 0 | Dec 11–13 | Accounts and access |✅ Complete |
| 1 | Dec 14–20 | Azure foundation + ingestion | 🟨 In Progress |
| 2 | Dec 21–27 | Databricks + bronze | ⬜ |
| 3 | Dec 28 – Jan 3 | dbt core models (MVP) | ⬜ |
| 4 | Jan 4–10 | Ookla + broadband map | ⬜ |
| 5 | Jan 11–17 | Marts, findings, orchestration | ⬜ |
| 6 | Jan 18–24 | CI/CD, docs, polish | ⬜ |

Legend: ⬜ not started · 🟨 in progress · ✅ done · ⛔ blocked

**Key dates to watch**
- Azure: pay-as-you-go, USD 60 budget (free trial already used). 12-month free services end: ________
- Databricks trial (14 free DBU days) ends: ________
- Email send for M-Lab service account: 12th Dec, 2026, Got approved on 2026-12-15
- M-Lab service account approved: ________

## Blockers

- waiting for the M-LAB service account (Email Send 2026-12-12) (Not needed until function are created) , Got approved on 2026-12-15

## Session log

Newest first. One line per session: date · what changed · what's next.

- 2026-12-11 · Joined M-Lab Discuss (second Google account → `authuser=1`); queries now run as `measurement-lab`. Learned `ndt7_union` requires a `date` partition filter; docs updated · Next: run the Canada test query with `date`, save the schema, record bytes processed, create service account + email M-Lab
- 2026-12-10 · Plan, data sources, CLAUDE.md and README skeleton written · Next: Week 0 tasks (M-Lab Discuss, first query, service-account email, GitHub repo)

- 2026-12-12 · Compared ndt7_union vs ndt7 for one day of CA tests (39.09 GB vs 324 MB scanned, 196,731 vs 192,541 rows, 2.1% gap) → chose ndt.ndt7, ADR-0002 drafted; `id` confirmed unique (candidate PK); schema saved to docs/mlab_schema.csv; GCP project + service account created and M-Lab emailed; repo live on GitHub; Azure CLI, Terraform, Databricks CLI, Func Core Tools installed · Next: Week 1, create Azure account (Mon Dec 14) · Blocker: waiting on M-Lab SA approval
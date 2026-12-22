# Architecture Decision Records

One short file per significant decision: hard to reverse, not obvious, or chosen between real alternatives.

**Rules**
- File name: `NNNN-short-title.md`, numbered in order and never reused.
- Status: `Proposed` → `Accepted` → (later, maybe) `Superseded by ADR-NNNN`.
- Don't rewrite an accepted ADR. If the decision changes, write a new ADR and mark the old one superseded.
- Keep it under a page, in plain words.

## Index

| # | Decision | Status | Week |
|---|---|---|---|
| [0001](0001-why-azure-databricks-dbt.md) | Why Azure + Databricks + dbt | Accepted | 1 |
| [0002](0002-mlab-ndt7-over-union.md) | Querying M-Lab: source table, quality flags and cost | Accepted | 1 |
| [0003](0003-geography-point-in-polygon.md) | Geography conformance: point-in-polygon to CSD | Accepted | 1 |
| [0004](0004-peak-hour-and-time-zones.md) | Peak-hour definition and time zones | Proposed | 5 |
| [0005](0005-databricks-under-budget.md) | Keeping Azure Databricks under budget | Proposed | 2 |
| [0006](0006-terraform-remote-state.md) | Terraform remote state in Azure Storage | Accepted | 1 |
| [0007](0007-event-driven-orchestration.md) | Event-driven orchestration: manifest marker + file arrival trigger | Proposed | 5 |
| [0008](0008-ised-landing.md) | Landing ISED site data: change detection, invalid rows and contact data | Accepted | 1 |

## Template

```markdown
# ADR-NNNN: Title

**Status:** Proposed | Accepted (YYYY-MM-DD) | Superseded by ADR-NNNN
**Date:** YYYY-MM-DD

## Context
What problem or constraint forced a decision? (2–4 sentences)

## Options
1. Option A: pros / cons
2. Option B: pros / cons

## Decision
We chose …, because …

## Consequences
What becomes easier, what becomes harder, what we must now do.
```

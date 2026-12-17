# ADR-0005: Keeping Azure Databricks under budget

**Status:** Proposed
**Date:** _write in Week 2_

## Context
<!-- The Azure free trial was already used, so the project runs on pay-as-you-go with a USD 30/month budget (~USD 60 total). Databricks compute is the main cost. -->

## Options
<!-- e.g.
1. Default setup: secure cluster connectivity (creates a NAT gateway), SQL warehouse for dbt + BI
2. Budget setup: `no_public_ip = false`, single-node cluster for notebooks/dbt/BI, job compute for schedules, schedules paused
3. Databricks Free Edition only (no ADLS, no Terraform for the workspace)
Pros / cons: cost, realism, what skills each shows. -->

## Decision
<!-- What you chose and why. Include real numbers from Cost Management once you have them. -->

## Consequences
<!-- Public IPs on cluster nodes, no SQL warehouse features, manual unpausing for demos, what you'd change with a real budget. -->

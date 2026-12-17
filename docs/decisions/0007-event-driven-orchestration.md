# ADR-0007: Event-driven orchestration: manifest marker + file arrival trigger

**Status:** Proposed (added Dec 17, 2026)
**Date:** _write in Week 5_

## Context
<!-- Extraction runs in Azure Functions (timers) and ADF; transformation runs in a Databricks job (bronze → dbt). With separate schedules, Databricks doesn't know whether extraction finished: it would run at a guessed time and could process a half-written day. -->

## Options
<!-- e.g.
1. Two independent schedules (Function at 06:00, Databricks at 07:00): simplest; relies on timing; Auto Loader + freshness tests soften failures
2. File arrival trigger on `landing/_manifests/`, with each extractor writing its manifest last as the completion marker: event-driven, no extra service, works for Functions and ADF alike
3. The Function calls the Databricks Jobs API at the end of its run: direct, but couples the extractor to Databricks and needs the Function's identity added to the workspace
4. ADF master pipeline: Function → wait → Databricks job: one orchestrator with full lineage of runs, more moving parts and some cost
Pros / cons: reliability, coupling, cost, what each shows in an interview. -->

## Decision
<!-- What you chose and why. Include what you verified about the file arrival trigger (requirements, polling interval, limits). -->

## Consequences
<!-- Manifest must be written only after every data file succeeds; partial runs leave no manifest, so nothing triggers. What happens if two sources finish close together. `dbt source freshness` as the safety net. -->

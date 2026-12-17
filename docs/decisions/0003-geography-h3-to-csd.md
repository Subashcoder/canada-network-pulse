# ADR-0003: Geography conformance via H3 → CSD

**Status:** Proposed
**Date:** _write in Week 4_

## Context
<!-- Each source has a different geography: M-Lab lat/lon (IP geolocation, ~city level), ISED site coordinates, Ookla tiles, NBD hexagons, StatCan CSD polygons. Analysis needs one shared grain. -->

## Options
<!-- e.g.
1. Point-in-polygon spatial joins to CSD for every source
2. H3 resolution 7 as the join key, with a CSD → H3 polyfill lookup
3. Aggregate everything to province only
Pros / cons: accuracy, compute cost on Databricks, simplicity in dbt. -->

## Decision
<!-- What you chose and why (include the H3 resolution and what you found about edge cases). -->

## Consequences
<!-- Edge effects at CSD borders, hexes split across CSDs, how low-sample CSDs are flagged. -->

# ADR-0004: Peak-hour definition and time zones

**Status:** Proposed
**Date:** _write in Week 5_

## Context
<!-- Timestamps are stored in UTC. "Peak hour" only makes sense in the user's local time, and Canada spans six time zones (plus daylight saving, and places that don't observe it). -->

## Options
<!-- e.g.
1. Fixed UTC window for everyone
2. Local time per province via the `province_timezones` seed
3. Local time per CSD (more precise, more work)
And how "peak" is defined: a fixed window (e.g. 19:00–23:00 local) vs. derived from the data. -->

## Decision
<!-- What you chose, the exact peak window, and why. -->

## Consequences
<!-- Provinces with several time zones, DST edge cases, how this shows up in tests and findings. -->

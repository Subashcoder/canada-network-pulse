# ADR-0003: Geography conformance: point-in-polygon to CSD

**Status:** Accepted (2026-12-22)
**Date:** 2026-12-22

## Context
Analysis needs one shared grain, the 2021 census subdivision (CSD), but every source has a different geography: M-Lab test locations (IP geolocation, about city level), ISED site coordinates, Ookla's ~610 m tiles, National Broadband Data hexagons, and StatCan's CSD polygons. The plan was to polyfill each CSD to H3 resolution 7 cells and look up each point's cell.

Probing the StatCan boundary file (`lcsd000b21a_e`, DATA_SOURCES §5) found:
- **Very small CSDs.** 5,161 CSDs; the smallest `LANDAREA` is 0.0034 km². H3 publishes an average res 7 cell of about 5.16 km² (edge about 1.41 km). A CSD smaller than a cell can get no cell from a polyfill and silently drop out.
- **Very detailed shapes.** 19,580,418 vertices; the largest CSD (Qikiqtaaluk) has 3,545,024. Polyfilling full detail is the expensive step, so the plan needed simplified shapes.
- **Simplification fails our pass mark.** Before measuring, we agreed: the largest tolerance where every CSD's area changes by less than 0.5%, with no empty or invalid shapes. No tolerance tried passed. At 25 m the worst CSD changed by 13.153% (the total by only −0.0027%); at 50, 100 and 250 m the worst was 46%, 66% and 79%. Each pass took 12–16 minutes on a laptop.
- **54 invalid shapes**, all ring self-intersections. Shapely's `make_valid` fixes all of them with no measurable area change (+0.000000%).

## Options
1. **Point-in-polygon:** match each point (or tile/hexagon centre) to the CSD polygon it falls in. Exact; works for any CSD size; no simplification needed. Needs a spatial join with an index.
2. **H3 res 7 polyfill lookup:** CSD → cells, then point → cell → CSD. Simple equi-joins in dbt, but adds a second approximation, needs a fallback for tiny CSDs, and needs simplified shapes we couldn't produce within the pass mark.
3. **Province only:** trivial, but too coarse for the questions (rural vs urban, CSD-level claimed vs measured).

## Decision
**Option 1, point-in-polygon to CSD, for every source.**
- **Bronze stays as published:** boundaries land with their original geometry (EPSG:3347, invalid shapes included); the archived ZIP keeps the exact file.
- **Silver prepares the shapes** (`int_geo__csd_shapes`): `make_valid` first, because invalid shapes can give wrong "inside?" answers. No simplification by default. If it's ever needed for speed, it's judged by what matters here (the share of points whose CSD changes compared with full detail), with the pass mark set before measuring.
- **Match distinct coordinates, not rows.** IP geolocation repeats coordinates, so each distinct lon/lat is matched once and joined back. Points are converted to EPSG:3347 (cheap) so the shapes stay untouched.
- **Points that match no CSD** (water near the cartographic shoreline, outside Canada): count them first, then choose the rule (for example nearest CSD within a set distance, or unassigned). A point on a shared border goes to the lowest `CSDUID`, so each point gets exactly one CSD.
- **H3 stays for display, not assignment:** hexagon maps and finer-than-CSD views of ISED sites and Ookla tiles. M-Lab is never analysed at fine H3 (PROJECT_PLAN §4.1 #7).
- **Analysis unit is chosen from counts, not results.** Once tests and sites are mapped, the unit (CSD, rolled up to census division or province where a CSD falls short) is chosen from test counts, site counts and land area, with the minimum-n rule fixed **before** looking at any speed figures.

## Consequences
- Easier: no polyfill, no simplification, no tiny-CSD fallback; every point's CSD is exact for its coordinates; one dbt `unique` test proves each distinct coordinate maps to at most one CSD.
- Harder: a spatial join against full-detail shapes. Week 2 must check what our Databricks runtime offers (native spatial SQL functions, or Shapely/GeoPandas in a dbt Python model) and measure the run time.
- Harder: NBD hexagons (~25 km²) can straddle CSD borders; centre assignment puts the whole hexagon in one CSD. Decide centre vs area-weighted overlay when NBD is profiled (Week 4).
- M-Lab's CSD means "where the IP geolocates", not where the user is. State that in the findings.
- Must do: replace `int_geo__csd_h3` with `int_geo__csd_shapes`; replace the "every CSD has ≥1 H3 cell" test with "share of points matching no CSD" (`warn`, limit set after the first count); update CLAUDE.md's geography convention.

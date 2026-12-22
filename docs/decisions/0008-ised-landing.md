# ADR-0008: Landing ISED site data: change detection, invalid rows and contact data

**Status:** Accepted (2026-12-22)
**Date:** 2026-12-22

## Context
ISED publishes the terrestrial site extract as one ZIP (74.5 MB) holding one CSV (1.29 GB, 2,202,467 rows in the 2026-12-01 extract). Profiling (DATA_SOURCES §2) found:
- 944 rows (0.043%) aren't valid CSV: an address with commas inside quotes ISED didn't escape, so every later column shifts right.
- Three columns hold named people's contact details: `contact_name`, `business_telephone`, `email_address`.
- ISED doesn't state how often the extract changes, and serves only the current one: old extracts can't be downloaded again.
- Read whole, the CSV needs 1.42 GB of memory, too much for the planned Flex Consumption Function.

The landing layer should keep data "as received" for bronze, so each departure from that needs a reason.

## Options
1. **Change detection:** (a) skip if the partition's Parquet file exists; (b) compare the server's `ETag` / `Last-Modified`, then the ZIP's SHA-256, with the **latest manifest**.
2. **Partition:** (a) `extract_month` from the run date; (b) `extract_date` from the file's `Last-Modified`.
3. **Invalid rows:** (a) fail the run; (b) repair them by rejoining the split address; (c) quarantine them.
4. **Contact columns:** (a) land them and drop them in staging; (b) never land them.
5. **Original ZIP:** (a) don't keep it; (b) keep it as an archive.

## Decision
- **1b.** HEAD first: when nothing changed (most months), nothing is downloaded. The SHA-256 then catches a file that was touched but not changed. The manifest is the single record of what was landed. A run that crashes before its manifest leaves the old manifest in place, so the next run simply tries again. With 1a, an unattended timer would skip that extract forever.
- **2b.** The partition describes the data, not when we ran. Two extracts in one month are both kept; rerunning the same extract writes the same paths.
- **3c.** Repairing (3b) means guessing which commas belonged to the address. A few hundred rows from one licensee aren't worth that risk. Invalid rows land in `site_data_rejected/`, counted in the manifest (`rejected_rows`). **If more than 1% of rows are invalid, the run fails and lands nothing:** that means the format changed, and a broken snapshot would look like thousands of changed sites. The 1% limit was set before seeing any later extract.
- **4b. Data minimization.** We never need these columns, so they shouldn't sit in our lake, not even in bronze. Arrow never reads them (`include_columns`). In quarantined rows, the contact fields are blanked: the extra fields start at `location` (field 12), so fields 9–11 are still the contact fields.
- **5b.** The ZIP is the only way to replay history if parsing changes, because ISED keeps no old extracts. It **does** contain the contact columns. We accept that because: the data is published openly by ISED; the archive sits in the private `landing` container (Entra ID only, no keys); and bronze never reads `site_data_archive/`.

Also: every column lands as text, and empty values stay `""` (staging decides what they mean). Column names lose only the BOM and the trailing `*`; the original header is kept in the manifest. The CSV is streamed from inside the ZIP in 32 MB batches, so memory stays small.

## Consequences
- Easier: the monthly timer is cheap (a HEAD request most months), safe to rerun, and fits a small Function. Every landed extract can be traced to an exact file (`sha256`, `etag`, `last_modified` in the manifest).
- Harder: if the server changes the `ETag` without changing the content, each run downloads 74.5 MB only to find the same SHA-256. That's acceptable.
- Harder: bronze holds 944 fewer rows than ISED published (Skysurf rows in the example). Who owns them is checked from the quarantine file in Week 2.
- Must do: the `Landing` protocol gains `upload_file`, `list_paths` and `read`; `build_manifest` gains `extra` fields. If ISED changes the header, the run fails (`SchemaMismatchError`) until `EXPECTED_HEADER` is updated on purpose.
- The archive keeps contact data. If the project is ever shared beyond a private lake, delete `site_data_archive/` or re-zip without those columns.

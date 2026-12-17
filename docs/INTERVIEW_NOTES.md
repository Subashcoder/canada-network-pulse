# Interview Notes

STAR stories from real work on this project: **S**ituation → **T**ask → **A**ction → **R**esult.
Only facts and numbers that actually happened. Add a story when something interesting goes wrong or gets solved; polish the best five in Week 6.

---

## 1. Cutting BigQuery scan cost about 120× before building the pipeline
*Data engineering · cost awareness · measuring before deciding* (Dec 12, 2026)

- **S:** The plan used M-Lab's recommended view, `ndt.ndt7_union`. A one-day test query for Canada scanned **39.09 GB**. A 12-month backfill plus daily re-pulls would multiply that.
- **T:** Find out what drives the cost and whether a cheaper source gives the same data.
- **A:** Used free dry runs to compare costs. Selecting only 3 columns from `ndt7_union` still scanned **38.66 GB**, so the view itself, not my column choice, was the cost. The base view `ndt.ndt7` scanned **324 MB** for the same columns. Checked coverage: **192,541 vs 196,731** Canadian rows for the same day (about **2.1%** fewer). Checked `id` uniqueness in both: no duplicates, no NULLs.
- **R:** Switched to `ndt.ndt7`: about **120× less scanned** for a 2.1% coverage loss, documented as a known caveat in ADR-0002. `id` confirmed as the candidate primary key.

## 2. A misleading "SubscriptionNotFound" error
*Azure troubleshooting* (Dec 15, 2026)

- **S:** Bootstrapping Terraform remote state. The resource group was created, but creating a storage account in the **same subscription** failed with `SubscriptionNotFound`.
- **T:** Work out why a subscription that clearly exists was "not found".
- **A:** The resource group succeeding showed the subscription was fine, so the problem was specific to Storage. Checked the resource provider: `Microsoft.Storage` was **not registered** on the newly upgraded pay-as-you-go subscription. Registered it, and registered the other providers the project needs at the same time.
- **R:** Storage account created. Added provider registration, with a wait-until-registered loop, to the bootstrap script, so a fresh subscription works on the first run.

## 3. Git Bash rewriting an Azure resource ID
*Tooling · cross-platform* (Dec 15, 2026)

- **S:** `az role assignment create --scope $SA_ID` failed with `MissingSubscription`, although the variable held a valid resource ID.
- **T:** Find why a correct ID was rejected.
- **A:** Git Bash (MSYS) converts arguments that start with `/` into Windows paths before passing them to Windows programs, so `/subscriptions/...` became `C:/Program Files/Git/subscriptions/...`. Fixed it with `MSYS_NO_PATHCONV=1`.
- **R:** Role assigned. The fix is exported at the top of the bootstrap script. Also added `.gitattributes` (`*.sh eol=lf`) so the script keeps Linux line endings for CI.

## 4. Disabling storage keys, and proving it
*Security · least privilege · verification* (Dec 17, 2026)

- **S:** The ADLS Gen2 data lake would hold all raw data. Storage account keys work like master passwords and are a common source of leaks.
- **T:** Make Entra ID identities with roles the only way in, with no keys anywhere.
- **A:** In Terraform: `shared_access_key_enabled = false`, `storage_use_azuread = true` on the provider, and an explicit **Storage Blob Data Contributor** role assignment for my identity (subscription Owner alone doesn't grant data access). Then tested both paths: an upload with `--auth-mode login` worked; access with `--auth-mode key` failed with **`KeyBasedAuthenticationNotPermitted`**.
- **R:** The data lake is Entra-only, and the control is **verified**, not just configured. The same pattern applies to the Function App and Databricks (managed identities).

## 5. Terraform remote state, and why it lives outside the project
*Infrastructure as code · design decision* (Dec 15, 2026)

- **S:** Terraform needs a state file. Local state would be lost with the laptop, and Week 6 CI can't read it.
- **T:** Choose where state lives, and make it safe and reproducible.
- **A:** Remote `azurerm` backend in its **own resource group**, created once by a documented CLI bootstrap script: LRS, blob versioning, TLS 1.2, no public access, Entra ID authentication (`use_azuread_auth`). Recorded the trade-offs in ADR-0006.
- **R:** `terraform plan` shows "Acquiring/Releasing state lock" (locking works), and destroying the project can never delete its own state.

## 6. Verification caught a provider bug that `terraform plan` couldn't see
*Infrastructure as code · verification · working with upstream issues* (Dec 17, 2026)

- **S:** Deployed a Flex Consumption Function App with a managed identity and identity-based runtime storage (storage keys disabled). `terraform plan` reported "No changes".
- **T:** Confirm the security design works in the live app, not just in the code.
- **A:** Listed the live app settings. Found an extra `AzureWebJobsStorage` setting with an **empty account key**, injected by the azurerm provider. The runtime would use it ahead of the identity-based `AzureWebJobsStorage__accountName`. Traced it to open provider issues (#30732, #33211; fix pending in PR #29099), compared the reported workarounds, and documented the trade-offs in `infra/terraform/KNOWN_ISSUES.md`.
- **R:** Caught weeks before code deployment, instead of as a silently failing timer. A Week 5 gate checks for the fix first, with two fallback options (delete the setting after apply, or the `azapi` provider). *Add the outcome in Week 5.*

---

## Smaller points (one-liners)

- **`plan` caught a bad name before anything was created:** Azure container names need 3–63 characters, so `uc` became `uc-managed`.
- **Server vs client fields:** grouping `server.Network.ASName` returned transit providers (Zayo, GTT, Cogent…), not Canadian ISPs. The user's ISP is in `client.Network.*`. Some Canadian clients test against overseas servers. *To check: share of tests, and whether to flag them (`is_remote_server`).*
- **Codes over names:** filter and join on `CountryCode` and ASN numbers, not names. Names change and have typos (one AS name started with a stray `"`).
- **Budget without a free trial:** USD 30/month budget with forecast alerts; designed to keep Azure Databricks under about USD 60 (no NAT gateway, single-node cluster instead of a SQL warehouse, paused schedules). *Add real spend numbers from Cost Management in Week 6.*
- **Scope honesty:** M-Lab measures user-side internet performance (integrity KPIs: throughput, latency, loss). It can't separate fixed from mobile and has no RAN KPIs (accessibility, retainability), which only operators have. Ookla's `type=mobile` tiles give the clean mobile view.

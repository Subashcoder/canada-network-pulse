# Known issues: infra/terraform

## 1. Flex Consumption Function App gets a key-based `AzureWebJobsStorage` setting

**Found:** 2026-12-17, while verifying the Function App's app settings after `apply`
**Status:** Open. Re-check in **Week 5, before deploying any Function code**.
**Affects:** `azurerm_function_app_flex_consumption.main` (`function.tf`)

### What happens

Our config uses identity-based storage for the Functions runtime:
- `storage_authentication_type = "SystemAssignedIdentity"`
- app setting `AzureWebJobsStorage__accountName = stcnpdevfunczc1a`
- `shared_access_key_enabled = false` on that storage account

The azurerm provider **also** writes its own setting, with an empty key:

```
AzureWebJobsStorage = DefaultEndpointsProtocol=https;AccountName=stcnpdevfunczc1a;AccountKey=;EndpointSuffix=core.windows.net
```

The Functions runtime uses a setting named exactly `AzureWebJobsStorage` before any `AzureWebJobsStorage__*` settings. Once code is deployed, the host would likely fail to reach its storage, so timer leases and trigger sync would break. `terraform plan` shows no drift, because the provider created the setting itself: only checking the live app settings revealed it.

### Upstream

Open issues in `hashicorp/terraform-provider-azurerm`:
- **#30732**: storage arguments don't set the correct app settings
- **#33211**: `AzureWebJobsStorage` is stripped on Read and re-injected on Update (reported on 4.81.0)
- related: #29149, #29693
- fix expected in **PR #29099** (not merged as of Dec 17, 2026)

Workarounds reported there, and their problems:
- `AzureWebJobsStorage = ""` in `app_settings`: Azure has rejected empty values since May 2026
- `lifecycle { ignore_changes = [app_settings["AzureWebJobsStorage"]] }`: keeps the wrong value
- deleting the setting after apply: works, but the next update of the app re-adds it

### Week 5 checklist (before deploying code)

1. `terraform init -upgrade`, then read the azurerm changelog: is PR #29099 released?
2. `terraform plan` / `apply`, then:
   ```bash
   az functionapp config appsettings list --name <func-name> --resource-group rg-cnp-dev -o table
   ```
   There must be **no** plain `AzureWebJobsStorage` setting. `AzureWebJobsStorage__accountName` must be present.
3. If it's still there, choose:
   - **B. Delete it after each apply:**
     `az functionapp config appsettings delete --name <func-name> --resource-group rg-cnp-dev --setting-names AzureWebJobsStorage`
     (manually, or through a `terraform_data` + `local-exec` resource). Simple, but fragile.
   - **C. Manage the Function App with the `azapi` provider** (`azapi_resource` for `Microsoft.Web/sites`), which gives full control of the settings. Reliable, but it's a new tool: decide together and record it in an ADR.
4. After deploying code, confirm a timer run succeeds in Application Insights (`appi-cnp-dev`) with no storage errors.

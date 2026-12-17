# ADR-0006: Terraform remote state in Azure Storage

**Status:** Accepted (2026-12-15)
**Date:** 2026-12-15

## Context

Terraform keeps a **state file** that maps the code in `infra/terraform` to the real Azure resources it created. Without it, Terraform no longer knows what it manages. The state can also contain secrets (connection strings, keys), so it must never go into Git.

Two needs shape where it lives:
- **CI:** in Week 6, GitHub Actions runs `terraform plan` on every change to `infra/`. A runner can't see a file on my laptop.
- **Safety:** losing the laptop or deleting the folder should not mean losing track of what's deployed. Two runs at the same time should not overwrite each other.

## Options

1. **Local `terraform.tfstate`** on the laptop (gitignored)
   - ➕ no setup, no cost
   - ➖ lost if the laptop or folder is lost; no locking; CI can't use it
2. **Remote `azurerm` backend** in an Azure Storage blob container
   - ➕ survives the laptop; locking through a blob lease; CI can read it; versioning allows recovery
   - ➖ a one-time bootstrap (Terraform can't create the storage its own state lives in); a few cents a month

## Decision

**Option 2: remote state in Azure Storage**, bootstrapped once with the Azure CLI (`infra/bootstrap/bootstrap-tfstate.sh`):

| Setting | Value | Why |
|---|---|---|
| Resource group | `rg-cnp-tfstate` (Canada Central), separate from the project's `rg-cnp-dev` | destroying the main stack can never delete its own state |
| Storage account | `stcnptfstate7k2q`, Standard, **LRS** | cheapest; the state is a few KB, versioned, and recoverable with `terraform import` in the worst case. A production team might choose ZRS or GRS. |
| Hardening | anonymous blob access off, TLS 1.2 minimum | state can hold secrets |
| Blob versioning | on | recover an earlier state file after a bad apply |
| Container / key | `tfstate` / `cnp-dev.tfstate` | one key per environment |
| Authentication | Entra ID (`use_azuread_auth = true`); I hold **Storage Blob Data Contributor** on the account | no storage account keys to store or leak |

## Consequences

- **One manual step before the first `terraform init`:** run the bootstrap script once per subscription. The README's "how to run" section must say so.
- **The backend block can't use variables.** Terraform reads it before variables exist, so the names are written out in `versions.tf`. They are not secrets.
- **Week 6 CI** needs its own identity with Storage Blob Data Contributor on this account (planned: GitHub OIDC federated credential, no secrets in GitHub).
- **Being subscription Owner is not enough to read blobs with Entra ID.** Data access is a separate role and has to be assigned explicitly.
- **Problems hit during the bootstrap** (kept in the script as comments):
  - `SubscriptionNotFound` when creating the storage account: the real cause was that the **`Microsoft.Storage` resource provider wasn't registered** on the new pay-as-you-go subscription. Fixed with `az provider register`. The other providers the project needs were registered at the same time.
  - `MissingSubscription` on the role assignment: **Git Bash converted the `/subscriptions/...` scope into a Windows file path**. Fixed with `MSYS_NO_PATHCONV=1`.
  - `InvalidTagName`: spaces around `=` in `--tags purpose = tfstate`. Shell arguments must be written `key=value` with no spaces.

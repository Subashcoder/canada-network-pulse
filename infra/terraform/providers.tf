provider "azurerm" {
  features {
     key_vault {
      purge_soft_delete_on_destroy    = true  # destroy = permanently delete, so the name is free again
      recover_soft_deleted_key_vaults = true  # if a soft-deleted vault with this name exists, recover it instead of failing
    }
  }
  subscription_id     = var.subscription_id
  storage_use_azuread = true # storage date operates use entra ID, not account keys
}
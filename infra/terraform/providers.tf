provider "azurerm" {
  features {}
  subscription_id     = var.subscription_id
  storage_use_azuread = true # storage date operates use entra ID, not account keys
}
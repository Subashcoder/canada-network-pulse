terraform {
  required_version = ">= 1.6"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
  backend "azurerm" {
    resource_group_name  = "rg-cnp-tfstate"
    storage_account_name = "stcnptfstate7k2q"
    container_name       = "tfstate"
    key                  = "cnp-dev.tfstate"
    use_azuread_auth     = true # sign in with Entra ID, no storage keys
  }
}
locals {
  name_prefix = "${var.project}-${var.env}" # "cnp-dev"

  tags = {
    project    = "canada-network-pulse"
    env        = var.env
    owner      = var.owner
    managed_by = "terraform"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-${local.name_prefix}" # "rg-cnp-dev"
  location = var.location
  tags     = local.tags
}
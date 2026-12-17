data "azurerm_client_config" "current" {}

# Random 4-character suffix, generated once and kept in state.
resource "random_string" "suffix" {
  length  = 4
  upper   = false
  special = false
}

# ADLS Gen2: the data lake
resource "azurerm_storage_account" "lake" {
  name                = "st${var.project}${var.env}lake${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS"
  access_tier              = "Hot"
  is_hns_enabled           = true # this makes it ADLS Gen2; can't be changed later

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # no account keys: Entra ID only

  tags = local.tags
}

# One container per name in the set
resource "azurerm_storage_container" "lake" {
  for_each = toset(["landing", "uc-managed"])

  name                  = each.key
  storage_account_id    = azurerm_storage_account.lake.id
  container_access_type = "private"
}

# For read and write data in the lake
resource "azurerm_role_assignment" "me_lake_data" {
  scope                = azurerm_storage_account.lake.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}
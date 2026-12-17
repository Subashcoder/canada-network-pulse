resource "azurerm_key_vault" "main" {
  name                = "kv-${local.name_prefix}-${random_string.suffix.result}"   # kv-cnp-dev-zc1a
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  rbac_authorization_enabled = true   # use Azure RBAC, not access policies
  soft_delete_retention_days = 7      # minimum
  purge_protection_enabled   = false  # can be turned on later, never off

  tags = local.tags
}

# You can manage secrets (create, read, update, delete)
resource "azurerm_role_assignment" "me_kv_secrets" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}
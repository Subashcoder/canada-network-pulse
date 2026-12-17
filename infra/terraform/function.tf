# ── Storage for the Functions runtime (NOT the data lake) ──────────────
resource "azurerm_storage_account" "func" {
  name                = "st${var.project}${var.env}func${random_string.suffix.result}" # stcnpdevfunczc1a
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS"

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # runtime uses the managed identity

  tags = local.tags
}

# Where Flex Consumption stores the deployment package (your zipped code)
resource "azurerm_storage_container" "func_deploy" {
  name                  = "deployments"
  storage_account_id    = azurerm_storage_account.func.id
  container_access_type = "private"
}

# ── Hosting plan: Flex Consumption ──────────────────────────────────────
resource "azurerm_service_plan" "func" {
  name                = "asp-${local.name_prefix}" # asp-cnp-dev
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"
  sku_name            = "FC1" # Flex Consumption

  tags = local.tags
}

# ── The Function App ─────────────────────────────────────────────────────
#    # KNOWN ISSUE: the provider injects a key-based AzureWebJobsStorage setting. See KNOWN_ISSUES.md #1.
resource "azurerm_function_app_flex_consumption" "main" {
  name                = "func-${local.name_prefix}-${random_string.suffix.result}" # func-cnp-dev-zc1a
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  service_plan_id     = azurerm_service_plan.func.id

  # Deployment package storage, accessed with the managed identity
  storage_container_type      = "blobContainer"
  storage_container_endpoint  = "${azurerm_storage_account.func.primary_blob_endpoint}${azurerm_storage_container.func_deploy.name}"
  storage_authentication_type = "SystemAssignedIdentity"

  runtime_name           = "python"
  runtime_version        = "3.11"
  instance_memory_in_mb  = 2048
  maximum_instance_count = 40 # the lowest allowed; a timer job never needs more

  identity {
    type = "SystemAssigned"
  }

  site_config {
    application_insights_connection_string = azurerm_application_insights.main.connection_string
  }

  app_settings = {
    AzureWebJobsStorage__accountName = azurerm_storage_account.func.name # identity-based runtime storage
    LAKE_ACCOUNT_NAME                = azurerm_storage_account.lake.name
    KEY_VAULT_URI                    = azurerm_key_vault.main.vault_uri
  }

  tags = local.tags
}

# ── Role assignments for the Function's managed identity ────────────────
locals {
  func_principal_id = azurerm_function_app_flex_consumption.main.identity[0].principal_id
}

resource "azurerm_role_assignment" "func_lake_data" {
  scope                = azurerm_storage_account.lake.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = local.func_principal_id
}

resource "azurerm_role_assignment" "func_kv_secrets" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = local.func_principal_id
}

resource "azurerm_role_assignment" "func_runtime_storage" {
  scope                = azurerm_storage_account.func.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = local.func_principal_id
}
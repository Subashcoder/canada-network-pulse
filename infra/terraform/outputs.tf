output "resource_group_name" {
  description = "Name of the main resource group."
  value       = azurerm_resource_group.main.name
}

output "lake_storage_account_name" {
  description = "ADLS Gen2 account name (used by the extractors)."
  value       = azurerm_storage_account.lake.name
}

output "lake_dfs_endpoint" {
  description = "ADLS Gen2 endpoint (abfss:// paths use this host)."
  value       = azurerm_storage_account.lake.primary_dfs_endpoint
}

output "key_vault_name" {
  description = "Key Vault name."
  value       = azurerm_key_vault.main.name
}

output "key_vault_uri" {
  description = "Key Vault URI (used in Key Vault references)."
  value       = azurerm_key_vault.main.vault_uri
}

output "log_analytics_workspace_name" {
  description = "Log Analytics workspace name."
  value       = azurerm_log_analytics_workspace.main.name
}

output "app_insights_name" {
  description = "Application Insights name."
  value       = azurerm_application_insights.main.name
}

output "function_app_name" {
  description = "Function App name (used when deploying code)."
  value       = azurerm_function_app_flex_consumption.main.name
}
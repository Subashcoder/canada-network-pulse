# Where all logs and telemetry are stored
resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-${local.name_prefix}" # log-cnp-dev
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  sku               = "PerGB2018" # pay per GB ingested (the standard pricing tier)
  retention_in_days = 30          # within the free retention window
  daily_quota_gb    = 0.5         # cost guardrail: stop ingesting after 0.5 GB/day

  tags = local.tags
}

# Application monitoring for the Function App, stored in the workspace above
resource "azurerm_application_insights" "main" {
  name                = "appi-${local.name_prefix}" # appi-cnp-dev
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  workspace_id         = azurerm_log_analytics_workspace.main.id # workspace-based
  application_type     = "other"
  daily_data_cap_in_gb = 0.5 # match the workspace guardrail
  retention_in_days    = 30  # match the workspace; >31 days costs extra

  tags = local.tags
}
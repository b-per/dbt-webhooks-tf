locals {
  source_dir           = var.source_dir != null ? var.source_dir : "${path.module}/../../src/proxy"
  clean_name           = replace(var.name, "-", "")
  consumer_secret_keys = nonsensitive(toset(keys(var.consumer_secrets)))
}

data "azurerm_client_config" "current" {}

# --- Package source ---

data "archive_file" "proxy" {
  type        = "zip"
  source_dir  = local.source_dir
  output_path = "${path.module}/../../builds/proxy-azure.zip"
}

# --- Storage ---

resource "azurerm_storage_account" "func" {
  name                     = "st${substr(local.clean_name, 0, 20)}"
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
  tags                     = var.tags
}

resource "azurerm_storage_container" "deployments" {
  name                  = "deployments"
  storage_account_id    = azurerm_storage_account.func.id
  container_access_type = "private"
}

resource "azurerm_storage_blob" "proxy" {
  name                   = "proxy-${data.archive_file.proxy.output_md5}.zip"
  storage_account_name   = azurerm_storage_account.func.name
  storage_container_name = azurerm_storage_container.deployments.name
  type                   = "Block"
  source                 = data.archive_file.proxy.output_path
  content_md5            = data.archive_file.proxy.output_md5
}

data "azurerm_storage_account_sas" "func" {
  connection_string = azurerm_storage_account.func.primary_connection_string
  https_only        = true
  start             = "2026-01-01"
  expiry            = "2028-01-01"

  resource_types {
    service   = false
    container = false
    object    = true
  }

  services {
    blob  = true
    queue = false
    table = false
    file  = false
  }

  permissions {
    read    = true
    write   = false
    delete  = false
    list    = false
    add     = false
    create  = false
    update  = false
    process = false
    tag     = false
    filter  = false
  }
}

# --- Key Vault ---

resource "azurerm_key_vault" "proxy" {
  name                       = "kv-${substr(local.clean_name, 0, 20)}"
  resource_group_name        = var.resource_group_name
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = false
  tags                       = var.tags
}

resource "azurerm_role_assignment" "deployer_kv" {
  scope                = azurerm_key_vault.proxy.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_key_vault_secret" "dbt_api_token" {
  name         = "dbt-api-token"
  value        = var.dbt_api_token
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

resource "azurerm_key_vault_secret" "webhook_hmac" {
  name         = "webhook-hmac-secret"
  value        = var.webhook_hmac_secret
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

resource "azurerm_key_vault_secret" "github_token" {
  name         = "github-token"
  value        = var.github_token
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

resource "azurerm_key_vault_secret" "consumer" {
  for_each     = local.consumer_secret_keys
  name         = lower(replace(each.key, "_", "-"))
  value        = var.consumer_secrets[each.key]
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

# --- Function App ---

resource "azurerm_service_plan" "proxy" {
  name                = "asp-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "Y1"
  tags                = var.tags
}

resource "azurerm_linux_function_app" "proxy" {
  name                = "func-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  service_plan_id     = azurerm_service_plan.proxy.id

  storage_account_name       = azurerm_storage_account.func.name
  storage_account_access_key = azurerm_storage_account.func.primary_access_key

  identity {
    type = "SystemAssigned"
  }

  site_config {
    application_stack {
      python_version = "3.11"
    }
    ftps_state = "Disabled"
  }

  app_settings = merge(
    {
      WEBSITE_RUN_FROM_PACKAGE       = "https://${azurerm_storage_account.func.name}.blob.core.windows.net/${azurerm_storage_container.deployments.name}/${azurerm_storage_blob.proxy.name}${data.azurerm_storage_account_sas.func.sas}"
      FUNCTIONS_WORKER_RUNTIME       = "python"
      AzureWebJobsFeatureFlags       = "EnableWorkerIndexing"
      SCM_DO_BUILD_DURING_DEPLOYMENT = "0"

      DBT_HOST        = var.dbt_host
      GITHUB_REPO     = var.github_repo
      CONSUMER_CONFIG = var.consumer_config
      LOG_LEVEL       = var.log_level

      DBT_API_TOKEN           = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.dbt_api_token.versionless_id})"
      DBT_WEBHOOK_HMAC_SECRET = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.webhook_hmac.versionless_id})"
      GITHUB_TOKEN            = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.github_token.versionless_id})"
    },
    var.consumer_env_vars,
    { for k in local.consumer_secret_keys : k => "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.consumer[k].versionless_id})" },
  )

  tags = var.tags
}

resource "azurerm_role_assignment" "func_kv" {
  scope                = azurerm_key_vault.proxy.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_linux_function_app.proxy.identity[0].principal_id
}

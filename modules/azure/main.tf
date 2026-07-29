locals {
  source_dir           = var.source_dir != null ? var.source_dir : "${path.module}/../../src/proxy"
  build_dir            = "${path.module}/../../builds/proxy-azure"
  clean_name           = replace(var.name, "-", "")
  consumer_secret_keys = nonsensitive(toset(keys(var.consumer_secrets)))

  # Keep the Function App stack and the interpreter we build wheels for in lockstep.
  python_version = "3.11"

  # The Python worker adds this path to sys.path; it is where a
  # SCM_DO_BUILD_DURING_DEPLOYMENT=0 package is expected to carry its deps.
  deps_subdir = ".python_packages/lib/site-packages"

  source_hash = sha1(join("", [
    for f in sort(fileset(local.source_dir, "**")) :
    filesha1("${local.source_dir}/${f}")
  ]))
}

data "azurerm_client_config" "current" {}

# --- Package source ---

# With WEBSITE_RUN_FROM_PACKAGE and SCM_DO_BUILD_DURING_DEPLOYMENT=0 nothing
# installs requirements.txt server-side, so `requests` and `azure-functions`
# have to be vendored into the zip.
resource "null_resource" "build" {
  triggers = {
    source_hash    = local.source_hash
    python_version = local.python_version
  }

  provisioner "local-exec" {
    # Single-quoted so a checkout path containing spaces does not split
    # into extra arguments.
    command = join(" ", [
      "'${path.module}/../../scripts/build-package.sh'",
      "'${local.source_dir}'",
      "'${local.build_dir}'",
      "'requirements-azure.txt'",
      "'${local.python_version}'",
      "'${local.deps_subdir}'",
    ])
  }
}

data "archive_file" "proxy" {
  type        = "zip"
  source_dir  = local.build_dir
  output_path = "${path.module}/../../builds/proxy-azure.zip"

  depends_on = [null_resource.build]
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

# A stable timestamp that only moves every rotation_days. Using timestamp()
# directly would change the SAS — and therefore the app setting — on every
# single apply, restarting the Function App each time.
resource "time_rotating" "sas" {
  rotation_days = var.sas_rotation_days
}

data "azurerm_storage_account_sas" "func" {
  connection_string = azurerm_storage_account.func.primary_connection_string
  https_only        = true

  # Validity is twice the rotation window so a freshly rotated token always
  # overlaps the one the running app is still using. Previously hardcoded to
  # 2026-01-01/2028-01-01, which would have silently expired.
  start  = time_rotating.sas.rfc3339
  expiry = timeadd(time_rotating.sas.rfc3339, "${var.sas_rotation_days * 48}h")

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

locals {
  consumer_secret_names = {
    for k in local.consumer_secret_keys : k => lower(replace(k, "_", "-"))
  }

  kv_secret_names = concat(
    ["dbt-api-token", "webhook-hmac-secret", "github-token"],
    values(local.consumer_secret_names),
  )

  # Built from the vault URI and secret name rather than from
  # azurerm_key_vault_secret.*.versionless_id.
  #
  # Referencing those resources would make the Function App depend on
  # var.webhook_hmac_secret, which comes from modules/core -- and modules/core
  # depends on this module's proxy_url (the app's own hostname). That is a
  # Terraform dependency cycle. Key Vault references are resolved by the
  # platform when the app starts, so the constructed string is equivalent.
  kv_reference = {
    for name in local.kv_secret_names :
    name => "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault.proxy.vault_uri}secrets/${name})"
  }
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
  name         = local.consumer_secret_names[each.key]
  value        = var.consumer_secrets[each.key]
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

# --- Function App ---

# A user-assigned identity, so the Key Vault role assignment can be created
# *before* the Function App exists. With a system-assigned identity the
# assignment necessarily comes after the app (it needs the app's principal ID),
# so the app's first start happens without read access and every Key Vault
# reference resolves empty until someone restarts it.
resource "azurerm_user_assigned_identity" "proxy" {
  name                = "id-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

resource "azurerm_role_assignment" "func_kv" {
  scope                = azurerm_key_vault.proxy.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.proxy.principal_id
}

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
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.proxy.id]
  }

  # Which identity resolves the @Microsoft.KeyVault(...) app settings.
  key_vault_reference_identity_id = azurerm_user_assigned_identity.proxy.id

  site_config {
    application_stack {
      python_version = local.python_version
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

      DBT_API_TOKEN           = local.kv_reference["dbt-api-token"]
      DBT_WEBHOOK_HMAC_SECRET = local.kv_reference["webhook-hmac-secret"]
      GITHUB_TOKEN            = local.kv_reference["github-token"]
    },
    var.consumer_env_vars,
    { for k, name in local.consumer_secret_names : k => local.kv_reference[name] },
  )

  tags = var.tags

  # Note: azurerm_key_vault_secret.webhook_hmac is deliberately absent. Its
  # value comes from modules/core, which depends on this app's hostname, so
  # depending on it here would recreate the cycle described above. The HMAC
  # secret lands on the second apply -- see "Bootstrap" in the README.
  depends_on = [
    azurerm_role_assignment.func_kv,
    azurerm_key_vault_secret.dbt_api_token,
    azurerm_key_vault_secret.github_token,
    azurerm_key_vault_secret.consumer,
  ]
}

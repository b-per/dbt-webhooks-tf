locals {
  source_dir           = var.source_dir != null ? var.source_dir : "${path.module}/../../src/proxy"
  build_dir            = "${path.module}/../../builds/proxy-gcp"
  consumer_secret_keys = nonsensitive(toset(keys(var.consumer_secrets)))

  python_version = "3.12"

  source_hash = sha1(join("", [
    for f in sort(fileset(local.source_dir, "**")) :
    filesha1("${local.source_dir}/${f}")
  ]))
}

# --- Package source ---

# Unlike AWS and Azure, GCP's Python buildpack installs requirements.txt at
# deploy time, so dependencies are not vendored. Staging still matters: zipping
# src/proxy directly would include any local __pycache__, changing output_md5
# and forcing a pointless redeploy after every local test run.
resource "null_resource" "build" {
  triggers = {
    source_hash = local.source_hash
  }

  provisioner "local-exec" {
    # Single-quoted so a checkout path containing spaces does not split
    # into extra arguments.
    command = join(" ", [
      "'${path.module}/../../scripts/build-package.sh'",
      "'${local.source_dir}'",
      "'${local.build_dir}'",
      "'none'",
      "'${local.python_version}'",
    ])
  }
}

data "archive_file" "proxy" {
  type        = "zip"
  source_dir  = local.build_dir
  output_path = "${path.module}/../../builds/proxy-gcp.zip"

  depends_on = [null_resource.build]
}

resource "google_storage_bucket" "source" {
  name                        = "${var.project_id}-${var.name}-source"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = true
}

resource "google_storage_bucket_object" "proxy" {
  name   = "proxy-${data.archive_file.proxy.output_md5}.zip"
  bucket = google_storage_bucket.source.name
  source = data.archive_file.proxy.output_path
}

# --- Secret Manager ---

resource "google_secret_manager_secret" "dbt_api_token" {
  secret_id = "${var.name}-dbt-api-token"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "dbt_api_token" {
  secret      = google_secret_manager_secret.dbt_api_token.id
  secret_data = var.dbt_api_token
}

resource "google_secret_manager_secret" "webhook_hmac" {
  secret_id = "${var.name}-webhook-hmac"
  replication {
    auto {}
  }
}

# The function mounts this secret at version "latest", which Cloud Run validates
# at deploy time -- so the secret needs at least one version before the function
# is created. It cannot be the real one: the real value comes from modules/core,
# which needs this function's URL to create the dbt Cloud webhook, and depending
# on it here is a Terraform cycle.
#
# So a constant placeholder unblocks the first apply, and the real value is added
# as a newer version (becoming "latest") once the webhook exists. Until then the
# proxy rejects every request with 401, which is the safe direction.
resource "google_secret_manager_secret_version" "webhook_hmac_bootstrap" {
  secret      = google_secret_manager_secret.webhook_hmac.id
  secret_data = "awaiting-dbt-cloud-webhook-hmac"
}

resource "google_secret_manager_secret_version" "webhook_hmac" {
  count = var.webhook_hmac_secret == "" ? 0 : 1

  secret      = google_secret_manager_secret.webhook_hmac.id
  secret_data = var.webhook_hmac_secret

  depends_on = [google_secret_manager_secret_version.webhook_hmac_bootstrap]
}

resource "google_secret_manager_secret" "github_token" {
  secret_id = "${var.name}-github-token"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "github_token" {
  secret      = google_secret_manager_secret.github_token.id
  secret_data = var.github_token
}

resource "google_secret_manager_secret" "consumer" {
  for_each  = local.consumer_secret_keys
  secret_id = "${var.name}-${lower(replace(each.key, "_", "-"))}"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "consumer" {
  for_each    = local.consumer_secret_keys
  secret      = google_secret_manager_secret.consumer[each.key].id
  secret_data = var.consumer_secrets[each.key]
}

# --- Service Account ---

resource "google_service_account" "proxy" {
  account_id   = "${var.name}-sa"
  display_name = "dbt Webhook Proxy Service Account"
}

resource "google_secret_manager_secret_iam_member" "dbt_api_token" {
  secret_id = google_secret_manager_secret.dbt_api_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.proxy.email}"
}

resource "google_secret_manager_secret_iam_member" "webhook_hmac" {
  secret_id = google_secret_manager_secret.webhook_hmac.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.proxy.email}"
}

resource "google_secret_manager_secret_iam_member" "github_token" {
  secret_id = google_secret_manager_secret.github_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.proxy.email}"
}

resource "google_secret_manager_secret_iam_member" "consumer" {
  for_each  = local.consumer_secret_keys
  secret_id = google_secret_manager_secret.consumer[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.proxy.email}"
}

# --- Cloud Function ---

resource "google_cloudfunctions2_function" "proxy" {
  name        = var.name
  location    = var.region
  description = "dbt Cloud webhook proxy"

  build_config {
    runtime     = "python${replace(local.python_version, ".", "")}"
    entry_point = "main"

    source {
      storage_source {
        bucket = google_storage_bucket.source.name
        object = google_storage_bucket_object.proxy.name
      }
    }
  }

  service_config {
    max_instance_count    = 10
    min_instance_count    = 0
    available_memory      = "256M"
    timeout_seconds       = 60
    ingress_settings      = "ALLOW_ALL"
    service_account_email = google_service_account.proxy.email

    environment_variables = merge(
      {
        DBT_HOST        = var.dbt_host
        GITHUB_REPO     = var.github_repo
        CONSUMER_CONFIG = var.consumer_config
        LOG_LEVEL       = var.log_level
      },
      var.consumer_env_vars,
    )

    secret_environment_variables {
      key        = "DBT_API_TOKEN"
      project_id = var.project_id
      secret     = google_secret_manager_secret.dbt_api_token.secret_id
      version    = "latest"
    }

    secret_environment_variables {
      key        = "DBT_WEBHOOK_HMAC_SECRET"
      project_id = var.project_id
      secret     = google_secret_manager_secret.webhook_hmac.secret_id
      version    = "latest"
    }

    secret_environment_variables {
      key        = "GITHUB_TOKEN"
      project_id = var.project_id
      secret     = google_secret_manager_secret.github_token.secret_id
      version    = "latest"
    }

    dynamic "secret_environment_variables" {
      for_each = local.consumer_secret_keys
      content {
        key        = secret_environment_variables.value
        project_id = var.project_id
        secret     = google_secret_manager_secret.consumer[secret_environment_variables.value].secret_id
        version    = "latest"
      }
    }
  }

  # google_secret_manager_secret_version.webhook_hmac is deliberately absent:
  # its value flows from modules/core, which depends on this function's URL.
  # The bootstrap version below satisfies the deploy-time "latest" check without
  # creating that cycle. See "Bootstrap" in the README.
  depends_on = [
    google_secret_manager_secret_version.dbt_api_token,
    google_secret_manager_secret_version.webhook_hmac_bootstrap,
    google_secret_manager_secret_version.github_token,
    google_secret_manager_secret_version.consumer,
    google_secret_manager_secret_iam_member.dbt_api_token,
    google_secret_manager_secret_iam_member.webhook_hmac,
    google_secret_manager_secret_iam_member.github_token,
    google_secret_manager_secret_iam_member.consumer,
  ]
}

# Allow unauthenticated invocation (dbt Cloud webhooks can't authenticate)
resource "google_cloud_run_v2_service_iam_member" "invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloudfunctions2_function.proxy.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

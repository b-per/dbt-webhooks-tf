locals {
  source_dir = var.source_dir != null ? var.source_dir : "${path.module}/../../src/proxy"
}

# --- Package source ---

data "archive_file" "proxy" {
  type        = "zip"
  source_dir  = local.source_dir
  output_path = "${path.module}/../../builds/proxy-gcp.zip"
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

resource "google_secret_manager_secret_version" "webhook_hmac" {
  secret      = google_secret_manager_secret.webhook_hmac.id
  secret_data = var.webhook_hmac_secret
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

resource "google_secret_manager_secret" "splunk_hec_token" {
  count     = var.splunk_hec_url != "" ? 1 : 0
  secret_id = "${var.name}-splunk-hec-token"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "splunk_hec_token" {
  count       = var.splunk_hec_url != "" ? 1 : 0
  secret      = google_secret_manager_secret.splunk_hec_token[0].id
  secret_data = var.splunk_hec_token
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

resource "google_secret_manager_secret_iam_member" "splunk_hec_token" {
  count     = var.splunk_hec_url != "" ? 1 : 0
  secret_id = google_secret_manager_secret.splunk_hec_token[0].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.proxy.email}"
}

# --- Cloud Function ---

resource "google_cloudfunctions2_function" "proxy" {
  name        = var.name
  location    = var.region
  description = "dbt Cloud webhook proxy"

  build_config {
    runtime     = "python312"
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
      var.splunk_hec_url != "" ? { SPLUNK_HEC_URL = var.splunk_hec_url } : {}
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
      for_each = var.splunk_hec_url != "" ? toset(["enabled"]) : toset([])
      content {
        key        = "SPLUNK_HEC_TOKEN"
        project_id = var.project_id
        secret     = google_secret_manager_secret.splunk_hec_token[0].secret_id
        version    = "latest"
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_version.dbt_api_token,
    google_secret_manager_secret_version.webhook_hmac,
    google_secret_manager_secret_version.github_token,
    google_secret_manager_secret_version.splunk_hec_token,
    google_secret_manager_secret_iam_member.dbt_api_token,
    google_secret_manager_secret_iam_member.webhook_hmac,
    google_secret_manager_secret_iam_member.github_token,
    google_secret_manager_secret_iam_member.splunk_hec_token,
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

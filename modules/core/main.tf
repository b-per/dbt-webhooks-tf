# --- dbt Cloud CI Job ---

resource "dbtcloud_job" "ci" {
  name           = var.ci_job_name
  project_id     = var.dbt_project_id
  environment_id = var.dbt_environment_id
  execute_steps  = var.ci_job_commands

  deferring_environment_id = var.ci_deferring_environment_id

  triggers = {
    github_webhook       = false
    git_provider_webhook = false
    schedule             = false
    on_merge             = false
  }

  schedule_days = [0, 1, 2, 3, 4, 5, 6]
  schedule_type = "days_of_week"

  lifecycle {
    # The default ci_job_commands use `state:modified+`, which needs somewhere
    # to defer to. Without it the job runs but selects nothing, which looks like
    # a passing CI check.
    precondition {
      condition = var.ci_deferring_environment_id != null || !anytrue([
        for cmd in var.ci_job_commands : can(regex("state:", cmd))
      ])
      error_message = "ci_job_commands use state: comparison, so ci_deferring_environment_id must be set (normally your production environment)."
    }
  }
}

# --- dbt Cloud Webhook ---

resource "dbtcloud_webhook" "proxy" {
  name        = var.webhook_name
  description = "Routes dbt Cloud events to the webhook proxy"
  client_url  = var.proxy_url
  event_types = var.webhook_event_types
  job_ids     = []
  active      = true
}

# --- Assemble consumer config ---

locals {
  default_routes = [
    {
      event_type = "job.run.completed"
      job_ids    = [dbtcloud_job.ci.id]
      consumer   = "github"
      action     = "update_check_run"
    },
    {
      event_type = "job.run.errored"
      job_ids    = []
      consumer   = "github"
      action     = "create_failure_issue"
    },
  ]

  routes          = length(var.consumer_routes) > 0 ? var.consumer_routes : local.default_routes
  consumer_config = jsonencode({ routes = local.routes })
}

# --- GitHub Repository Secrets ---

resource "github_actions_secret" "dbt_token" {
  repository      = var.github_repo_name
  secret_name     = "DBT_TOKEN"
  plaintext_value = var.dbt_api_token
}

resource "github_actions_secret" "dbt_account_id" {
  repository      = var.github_repo_name
  secret_name     = "DBT_ACCOUNT_ID"
  plaintext_value = tostring(var.dbt_account_id)
}

resource "github_actions_variable" "dbt_job_id" {
  repository    = var.github_repo_name
  variable_name = "DBT_CI_JOB_ID"
  value         = tostring(dbtcloud_job.ci.id)
}

resource "github_actions_variable" "dbt_host" {
  repository    = var.github_repo_name
  variable_name = "DBT_HOST"
  value         = var.dbt_host
}

variable "dbt_account_id" {
  description = "dbt Cloud account ID"
  type        = number
}

variable "dbt_project_id" {
  description = "dbt Cloud project ID"
  type        = number
}

variable "dbt_environment_id" {
  description = "dbt Cloud environment ID for CI jobs"
  type        = number
}

variable "dbt_host" {
  description = "dbt Cloud host"
  type        = string
  default     = "cloud.getdbt.com"
}

variable "dbt_api_token" {
  description = "dbt Cloud API token"
  type        = string
  sensitive   = true
}

variable "github_repo_owner" {
  description = "GitHub repository owner"
  type        = string
}

variable "github_repo_name" {
  description = "GitHub repository name"
  type        = string
}

variable "github_token" {
  description = "GitHub token for setting repository secrets"
  type        = string
  sensitive   = true
}

variable "proxy_url" {
  description = "URL of the deployed webhook proxy function"
  type        = string
}

variable "ci_job_name" {
  description = "Name for the dbt Cloud CI job"
  type        = string
  default     = "CI Job (Webhook Proxy)"
}

variable "ci_job_commands" {
  description = "dbt commands to run in the CI job"
  type        = list(string)
  default     = ["dbt build -s state:modified+ --fail-fast"]
}

variable "ci_deferring_environment_id" {
  description = "dbt Cloud environment ID to defer to (typically production)"
  type        = number
  default     = null
}

variable "webhook_name" {
  description = "Name for the dbt Cloud webhook"
  type        = string
  default     = "Webhook Proxy"
}

variable "webhook_event_types" {
  description = "Event types for the webhook"
  type        = list(string)
  default     = ["job.run.completed", "job.run.errored"]
}

variable "consumer_routes" {
  description = "Consumer routing configuration"
  type = list(object({
    event_type = string
    job_ids    = list(number)
    consumer   = string
    action     = string
  }))
  default = []
}

variable "name" {
  description = "Name prefix for all resources"
  type        = string
  default     = "dbt-webhook-proxy"
}

variable "resource_group_name" {
  description = "Azure resource group name"
  type        = string
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "eastus"
}

variable "dbt_api_token" {
  description = "dbt Cloud API token"
  type        = string
  sensitive   = true
}

variable "dbt_host" {
  description = "dbt Cloud host"
  type        = string
  default     = "cloud.getdbt.com"
}

variable "github_token" {
  description = "GitHub token for workflow dispatch"
  type        = string
  sensitive   = true
}

variable "github_repo" {
  description = "GitHub repository (owner/repo format)"
  type        = string
}

variable "webhook_hmac_secret" {
  description = "HMAC secret from dbt Cloud webhook"
  type        = string
  sensitive   = true
  default     = ""
}

variable "consumer_secrets" {
  description = "Secret environment variables for consumers (e.g. SPLUNK_HEC_TOKEN, DATADOG_API_KEY)"
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "consumer_env_vars" {
  description = "Non-secret environment variables for consumers (e.g. DATADOG_SITE)"
  type        = map(string)
  default     = {}
}

variable "consumer_config" {
  description = "JSON consumer routing config"
  type        = string
  default     = "{\"routes\": []}"
}

variable "log_level" {
  description = "Log level for the proxy function"
  type        = string
  default     = "INFO"
}

variable "source_dir" {
  description = "Path to the proxy source code directory"
  type        = string
  default     = null
}

variable "sas_rotation_days" {
  description = "How often the storage SAS used for WEBSITE_RUN_FROM_PACKAGE is rotated. Tokens are issued with twice this validity so a rotated token overlaps the one in use."
  type        = number
  default     = 90
}

variable "tags" {
  description = "Tags to apply to all resources"
  type        = map(string)
  default     = {}
}

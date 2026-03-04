output "ci_job_id" {
  description = "ID of the dbt Cloud CI job"
  value       = dbtcloud_job.ci.id
}

output "webhook_id" {
  description = "ID of the dbt Cloud webhook"
  value       = dbtcloud_webhook.proxy.id
}

output "webhook_hmac_secret" {
  description = "HMAC secret for validating webhook payloads"
  value       = dbtcloud_webhook.proxy.hmac_secret
  sensitive   = true
}

output "consumer_config" {
  description = "Assembled consumer config JSON for the proxy function"
  value       = local.consumer_config
}

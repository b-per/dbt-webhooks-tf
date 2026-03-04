output "proxy_url" {
  description = "Public URL of the webhook proxy"
  value       = google_cloudfunctions2_function.proxy.url
}

output "function_name" {
  description = "Name of the Cloud Function"
  value       = google_cloudfunctions2_function.proxy.name
}

output "service_account_email" {
  description = "Email of the function's service account"
  value       = google_service_account.proxy.email
}

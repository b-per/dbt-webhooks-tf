output "proxy_url" {
  description = "Public URL of the webhook proxy"
  value       = "https://${azurerm_linux_function_app.proxy.default_hostname}/api/webhook"
}

output "function_name" {
  description = "Name of the Azure Function"
  value       = azurerm_linux_function_app.proxy.name
}

output "key_vault_id" {
  description = "ID of the Key Vault"
  value       = azurerm_key_vault.proxy.id
}

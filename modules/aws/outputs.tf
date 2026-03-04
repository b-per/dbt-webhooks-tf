output "proxy_url" {
  description = "Public URL of the webhook proxy"
  value       = "${aws_apigatewayv2_stage.default.invoke_url}/webhook"
}

output "function_name" {
  description = "Name of the Lambda function"
  value       = aws_lambda_function.proxy.function_name
}

output "function_arn" {
  description = "ARN of the Lambda function"
  value       = aws_lambda_function.proxy.arn
}

output "secret_arn" {
  description = "ARN of the Secrets Manager secret"
  value       = aws_secretsmanager_secret.proxy.arn
}

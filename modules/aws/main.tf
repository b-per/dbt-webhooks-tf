locals {
  source_dir = var.source_dir != null ? var.source_dir : "${path.module}/../../src/proxy"
}

# --- Package Lambda ---

data "archive_file" "proxy" {
  type        = "zip"
  source_dir  = local.source_dir
  output_path = "${path.module}/../../builds/proxy-aws.zip"
}

# --- Secrets Manager ---

resource "aws_secretsmanager_secret" "proxy" {
  name                    = "${var.name}/secrets"
  recovery_window_in_days = 7
  tags                    = var.tags
}

resource "aws_secretsmanager_secret_version" "proxy" {
  secret_id = aws_secretsmanager_secret.proxy.id
  secret_string = jsonencode(merge(
    {
      DBT_API_TOKEN           = var.dbt_api_token
      DBT_WEBHOOK_HMAC_SECRET = var.webhook_hmac_secret
      GITHUB_TOKEN            = var.github_token
    },
    var.consumer_secrets,
  ))
}

# --- IAM ---

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.name}-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = var.tags
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "lambda_secrets" {
  statement {
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.proxy.arn]
  }
}

resource "aws_iam_policy" "lambda_secrets" {
  name   = "${var.name}-lambda-secrets"
  policy = data.aws_iam_policy_document.lambda_secrets.json
  tags   = var.tags
}

resource "aws_iam_role_policy_attachment" "lambda_secrets" {
  role       = aws_iam_role.lambda.name
  policy_arn = aws_iam_policy.lambda_secrets.arn
}

# --- Lambda ---

resource "aws_lambda_function" "proxy" {
  function_name    = var.name
  role             = aws_iam_role.lambda.arn
  handler          = "main_aws.handler"
  runtime          = "python3.12"
  timeout          = 30
  memory_size      = 128
  filename         = data.archive_file.proxy.output_path
  source_code_hash = data.archive_file.proxy.output_base64sha256
  tags             = var.tags

  environment {
    variables = merge(
      {
        SECRET_ARN      = aws_secretsmanager_secret.proxy.arn
        DBT_HOST        = var.dbt_host
        GITHUB_REPO     = var.github_repo
        CONSUMER_CONFIG = var.consumer_config
        LOG_LEVEL       = var.log_level
      },
      var.consumer_env_vars,
    )
  }

  depends_on = [
    aws_iam_role_policy_attachment.lambda_logs,
    aws_iam_role_policy_attachment.lambda_secrets,
  ]
}

# --- API Gateway ---

resource "aws_apigatewayv2_api" "proxy" {
  name          = var.name
  protocol_type = "HTTP"
  tags          = var.tags
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.proxy.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.proxy.invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "webhook" {
  api_id    = aws_apigatewayv2_api.proxy.id
  route_key = "POST /webhook"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.proxy.id
  name        = "$default"
  auto_deploy = true
  tags        = var.tags
}

resource "aws_lambda_permission" "api_gw" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.proxy.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.proxy.execution_arn}/*/*"
}

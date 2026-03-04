# dbt Cloud Webhook Proxy Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a multi-cloud Terraform-managed webhook proxy that receives dbt Cloud events and routes them to GitHub Actions consumers.

**Architecture:** Shared `core` module for dbt Cloud + GitHub resources, cloud-specific modules (AWS/GCP/Azure) for serverless function + secrets. Stateless Python proxy with config-driven consumer routing. Reusable GitHub composite actions for merge queue CI and failure issue creation.

**Tech Stack:** Terraform (dbt Cloud provider, AWS/GCP/Azure providers, GitHub provider), Python 3.12, GitHub Actions

---

### Task 1: Project Scaffolding

**Files:**
- Create: `modules/core/main.tf`, `modules/core/variables.tf`, `modules/core/outputs.tf`, `modules/core/versions.tf`
- Create: `modules/aws/main.tf`, `modules/aws/variables.tf`, `modules/aws/outputs.tf`, `modules/aws/versions.tf`
- Create: `modules/gcp/main.tf`, `modules/gcp/variables.tf`, `modules/gcp/outputs.tf`, `modules/gcp/versions.tf`
- Create: `modules/azure/main.tf`, `modules/azure/variables.tf`, `modules/azure/outputs.tf`, `modules/azure/versions.tf`
- Create: `src/proxy/requirements.txt`
- Create: `.gitignore`

**Step 1: Initialize git repo**

```bash
cd /Users/bper/dev/tf-dbt-webhooks
git init
```

**Step 2: Create .gitignore**

```
# Terraform
.terraform/
*.tfstate
*.tfstate.*
*.tfplan
.terraform.lock.hcl
crash.log

# Python
__pycache__/
*.pyc
*.pyo
.venv/
*.egg-info/
dist/
builds/
.build/
.tmp/

# IDE
.idea/
.vscode/
*.swp

# OS
.DS_Store
```

**Step 3: Create directory structure and empty module files**

Create all the directories and placeholder files with `required_providers` blocks:

`modules/core/versions.tf`:
```hcl
terraform {
  required_version = ">= 1.0"
  required_providers {
    dbtcloud = {
      source  = "dbt-labs/dbtcloud"
      version = "~> 1.0"
    }
    github = {
      source  = "integrations/github"
      version = "~> 6.0"
    }
  }
}
```

`modules/aws/versions.tf`:
```hcl
terraform {
  required_version = ">= 1.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.0"
    }
  }
}
```

`modules/gcp/versions.tf`:
```hcl
terraform {
  required_version = ">= 1.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.0"
    }
  }
}
```

`modules/azure/versions.tf`:
```hcl
terraform {
  required_version = ">= 1.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.0"
    }
  }
}
```

`src/proxy/requirements.txt`:
```
requests>=2.31,<3
```

**Step 4: Commit**

```bash
git add -A
git commit -m "chore: scaffold project structure with module directories and provider versions"
```

---

### Task 2: Python Proxy — Core Handler and Config

**Files:**
- Create: `src/proxy/handler.py`
- Create: `src/proxy/config.py`

**Step 1: Write config.py**

```python
"""Consumer routing configuration."""

import json
import os
from dataclasses import dataclass


@dataclass
class Route:
    event_type: str
    job_ids: list[int]
    consumer: str
    action: str

    def matches(self, event_type: str, job_id: int) -> bool:
        if self.event_type != event_type:
            return False
        if self.job_ids and job_id not in self.job_ids:
            return False
        return True


def load_routes() -> list[Route]:
    raw = os.environ.get("CONSUMER_CONFIG", '{"routes": []}')
    data = json.loads(raw)
    return [Route(**r) for r in data["routes"]]
```

**Step 2: Write handler.py**

```python
"""Webhook proxy entry point."""

import hashlib
import hmac
import json
import logging
import os

from config import load_routes
from dbt_cloud import get_run_details
from consumers.github import dispatch_workflow

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def verify_hmac(payload: bytes, signature: str, secret: str) -> bool:
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def handle_event(payload: dict, raw_body: bytes, auth_header: str) -> dict:
    hmac_secret = os.environ.get("DBT_WEBHOOK_HMAC_SECRET", "")
    if not verify_hmac(raw_body, auth_header, hmac_secret):
        return {"statusCode": 401, "body": "Invalid signature"}

    event_type = payload.get("eventType", "")
    job_id = payload.get("data", {}).get("jobId", 0)
    run_id = payload.get("data", {}).get("runId", 0)

    routes = load_routes()
    matched = [r for r in routes if r.matches(event_type, job_id)]

    if not matched:
        logger.info("No matching routes for event_type=%s job_id=%s", event_type, job_id)
        return {"statusCode": 200, "body": "No matching routes"}

    dbt_host = os.environ.get("DBT_HOST", "cloud.getdbt.com")
    dbt_token = os.environ.get("DBT_API_TOKEN", "")
    account_id = payload.get("accountId", 0)

    run_details = get_run_details(
        host=dbt_host,
        token=dbt_token,
        account_id=account_id,
        run_id=run_id,
    )

    results = []
    for route in matched:
        if route.consumer == "github":
            result = dispatch_workflow(route=route, payload=payload, run_details=run_details)
            results.append(result)
        else:
            logger.warning("Unknown consumer: %s", route.consumer)

    return {"statusCode": 200, "body": json.dumps(results)}
```

**Step 3: Commit**

```bash
git add src/proxy/handler.py src/proxy/config.py
git commit -m "feat: add proxy core handler with HMAC verification and config-driven routing"
```

---

### Task 3: Python Proxy — dbt Cloud Client

**Files:**
- Create: `src/proxy/dbt_cloud.py`

**Step 1: Write dbt_cloud.py**

```python
"""dbt Cloud API client."""

import json
import logging

import requests

logger = logging.getLogger(__name__)


def get_run_details(host: str, token: str, account_id: int, run_id: int) -> dict:
    url = f"https://{host}/api/v2/accounts/{account_id}/runs/{run_id}/"
    headers = {
        "Authorization": f"Token {token}",
        "Content-Type": "application/json",
    }
    response = requests.get(url, headers=headers, timeout=10)
    response.raise_for_status()
    return response.json().get("data", {})


def parse_cause(run_details: dict) -> dict:
    """Parse JSON-encoded context from the cause field."""
    cause = run_details.get("cause", "")
    # The cause field may have a prefix like "Merge queue for ..." with JSON embedded
    # Try to parse the whole thing as JSON first
    try:
        return json.loads(cause)
    except (json.JSONDecodeError, TypeError):
        pass
    # If that fails, look for a JSON object within the string
    start = cause.find("{")
    end = cause.rfind("}")
    if start != -1 and end != -1:
        try:
            return json.loads(cause[start : end + 1])
        except (json.JSONDecodeError, TypeError):
            pass
    logger.warning("Could not parse cause field: %s", cause)
    return {}
```

**Step 2: Commit**

```bash
git add src/proxy/dbt_cloud.py
git commit -m "feat: add dbt Cloud API client with cause field parser"
```

---

### Task 4: Python Proxy — GitHub Consumer

**Files:**
- Create: `src/proxy/consumers/__init__.py`
- Create: `src/proxy/consumers/github.py`

**Step 1: Write consumers/__init__.py**

Empty file.

**Step 2: Write consumers/github.py**

```python
"""GitHub consumer — triggers workflow_dispatch events."""

import json
import logging
import os

import requests

from dbt_cloud import parse_cause

logger = logging.getLogger(__name__)


def dispatch_workflow(route: object, payload: dict, run_details: dict) -> dict:
    github_token = os.environ.get("GITHUB_TOKEN", "")
    github_repo = os.environ.get("GITHUB_REPO", "")  # "owner/repo"

    if not github_token or not github_repo:
        logger.error("GITHUB_TOKEN or GITHUB_REPO not configured")
        return {"error": "GitHub not configured"}

    action = route.action
    event_type = payload.get("eventType", "")
    data = payload.get("data", {})
    cause_data = parse_cause(run_details)

    # Build workflow inputs based on action type
    if action == "update_check_run":
        workflow_file = os.environ.get("GITHUB_WORKFLOW_UPDATE_CHECK", "dbt-cloud-update-check.yml")
        inputs = {
            "sha": cause_data.get("merge_group_sha", ""),
            "status": "success" if data.get("runStatus") == "Success" else "failure",
            "job_name": data.get("jobName", ""),
            "run_id": str(data.get("runId", "")),
            "run_url": f"https://{os.environ.get('DBT_HOST', 'cloud.getdbt.com')}/deploy/{payload.get('accountId')}/projects/{data.get('projectId')}/runs/{data.get('runId')}/",
        }
    elif action == "create_failure_issue":
        workflow_file = os.environ.get("GITHUB_WORKFLOW_CREATE_ISSUE", "dbt-cloud-create-issue.yml")
        inputs = {
            "run_id": str(data.get("runId", "")),
            "job_name": data.get("jobName", ""),
            "project_name": data.get("projectName", ""),
            "environment_name": data.get("environmentName", ""),
            "run_url": f"https://{os.environ.get('DBT_HOST', 'cloud.getdbt.com')}/deploy/{payload.get('accountId')}/projects/{data.get('projectId')}/runs/{data.get('runId')}/",
            "error_message": run_details.get("status_humanized", "Unknown error"),
        }
    else:
        logger.warning("Unknown action: %s", action)
        return {"error": f"Unknown action: {action}"}

    # Trigger workflow_dispatch
    url = f"https://api.github.com/repos/{github_repo}/actions/workflows/{workflow_file}/dispatches"
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body = {
        "ref": os.environ.get("GITHUB_DISPATCH_REF", "main"),
        "inputs": inputs,
    }

    response = requests.post(url, headers=headers, json=body, timeout=10)
    if response.status_code == 204:
        logger.info("Dispatched workflow %s with inputs %s", workflow_file, json.dumps(inputs))
        return {"status": "dispatched", "workflow": workflow_file}
    else:
        logger.error("Failed to dispatch workflow: %s %s", response.status_code, response.text)
        return {"error": f"Dispatch failed: {response.status_code}"}
```

**Step 3: Commit**

```bash
git add src/proxy/consumers/
git commit -m "feat: add GitHub consumer with workflow_dispatch for check runs and failure issues"
```

---

### Task 5: Python Proxy — Cloud-Specific Entry Points

**Files:**
- Create: `src/proxy/main_aws.py`
- Create: `src/proxy/main_gcp.py`
- Create: `src/proxy/main_azure.py`

Each cloud has a different function signature. The core logic stays in `handler.py`.

**Step 1: Write main_aws.py**

```python
"""AWS Lambda entry point."""

import json
import logging
import os

import boto3

logger = logging.getLogger(__name__)

_secrets_client = None
_secrets_cache = None


def _load_secrets():
    global _secrets_client, _secrets_cache
    if _secrets_cache is not None:
        return
    _secrets_client = boto3.client("secretsmanager")
    secret_arn = os.environ.get("SECRET_ARN", "")
    if secret_arn:
        resp = _secrets_client.get_secret_value(SecretId=secret_arn)
        secrets = json.loads(resp["SecretString"])
        for key, value in secrets.items():
            os.environ.setdefault(key, value)
    _secrets_cache = True


def handler(event, context):
    _load_secrets()
    from handler import handle_event

    body = event.get("body", "")
    if event.get("isBase64Encoded"):
        import base64
        body = base64.b64decode(body)
    else:
        body = body.encode("utf-8") if isinstance(body, str) else body

    payload = json.loads(body)
    auth_header = event.get("headers", {}).get("authorization", "")

    result = handle_event(payload=payload, raw_body=body, auth_header=auth_header)
    return {
        "statusCode": result.get("statusCode", 200),
        "headers": {"Content-Type": "application/json"},
        "body": result.get("body", ""),
    }
```

**Step 2: Write main_gcp.py**

```python
"""GCP Cloud Functions entry point."""

import json
import logging
import os

import functions_framework

logger = logging.getLogger(__name__)


@functions_framework.http
def main(request):
    from handler import handle_event

    raw_body = request.get_data()
    payload = json.loads(raw_body)
    auth_header = request.headers.get("authorization", "")

    result = handle_event(payload=payload, raw_body=raw_body, auth_header=auth_header)
    return (result.get("body", ""), result.get("statusCode", 200), {"Content-Type": "application/json"})
```

**Step 3: Write main_azure.py**

```python
"""Azure Functions entry point."""

import json
import logging
import os

import azure.functions as func

app = func.FunctionApp()
logger = logging.getLogger(__name__)


@app.route(route="webhook", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def webhook(req: func.HttpRequest) -> func.HttpResponse:
    from handler import handle_event

    raw_body = req.get_body()
    payload = json.loads(raw_body)
    auth_header = req.headers.get("authorization", "")

    result = handle_event(payload=payload, raw_body=raw_body, auth_header=auth_header)
    return func.HttpResponse(
        body=result.get("body", ""),
        status_code=result.get("statusCode", 200),
        headers={"Content-Type": "application/json"},
    )
```

**Step 4: Update requirements.txt**

```
requests>=2.31,<3
```

Note: Cloud-specific SDKs (`boto3`, `functions-framework`, `azure-functions`) are provided by the runtime, not bundled.

**Step 5: Commit**

```bash
git add src/proxy/main_aws.py src/proxy/main_gcp.py src/proxy/main_azure.py src/proxy/requirements.txt
git commit -m "feat: add cloud-specific entry points for AWS, GCP, and Azure"
```

---

### Task 6: Terraform Core Module

**Files:**
- Create: `modules/core/variables.tf`
- Create: `modules/core/main.tf`
- Create: `modules/core/outputs.tf`

**Step 1: Write variables.tf**

```hcl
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
```

**Step 2: Write main.tf**

```hcl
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
}

# --- dbt Cloud Webhook ---

resource "dbtcloud_webhook" "proxy" {
  name        = var.webhook_name
  description = "Routes dbt Cloud events to the webhook proxy"
  client_url  = var.proxy_url
  event_types = var.webhook_event_types
  job_ids     = []  # All jobs
  active      = true
}

# --- Assemble consumer config ---

locals {
  # If consumer_routes is empty, build a default config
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
```

**Step 3: Write outputs.tf**

```hcl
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
```

**Step 4: Commit**

```bash
git add modules/core/
git commit -m "feat: add core Terraform module for dbt Cloud CI job, webhook, and GitHub secrets"
```

---

### Task 7: Terraform AWS Module

**Files:**
- Create: `modules/aws/variables.tf`
- Create: `modules/aws/main.tf`
- Create: `modules/aws/outputs.tf`

**Step 1: Write variables.tf**

```hcl
variable "name" {
  description = "Name prefix for all resources"
  type        = string
  default     = "dbt-webhook-proxy"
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

variable "tags" {
  description = "Tags to apply to all resources"
  type        = map(string)
  default     = {}
}
```

**Step 2: Write main.tf**

```hcl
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
  secret_string = jsonencode({
    DBT_API_TOKEN          = var.dbt_api_token
    DBT_WEBHOOK_HMAC_SECRET = var.webhook_hmac_secret
    GITHUB_TOKEN           = var.github_token
  })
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
    variables = {
      SECRET_ARN      = aws_secretsmanager_secret.proxy.arn
      DBT_HOST        = var.dbt_host
      GITHUB_REPO     = var.github_repo
      CONSUMER_CONFIG = var.consumer_config
      LOG_LEVEL       = var.log_level
    }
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
```

**Step 3: Write outputs.tf**

```hcl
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
```

**Step 4: Commit**

```bash
git add modules/aws/
git commit -m "feat: add AWS Terraform module with Lambda, API Gateway, and Secrets Manager"
```

---

### Task 8: Terraform GCP Module

**Files:**
- Create: `modules/gcp/variables.tf`
- Create: `modules/gcp/main.tf`
- Create: `modules/gcp/outputs.tf`

**Step 1: Write variables.tf**

```hcl
variable "name" {
  description = "Name prefix for all resources"
  type        = string
  default     = "dbt-webhook-proxy"
}

variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
  default     = "us-central1"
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
```

**Step 2: Write main.tf**

```hcl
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
  replication { auto {} }
}

resource "google_secret_manager_secret_version" "dbt_api_token" {
  secret      = google_secret_manager_secret.dbt_api_token.id
  secret_data = var.dbt_api_token
}

resource "google_secret_manager_secret" "webhook_hmac" {
  secret_id = "${var.name}-webhook-hmac"
  replication { auto {} }
}

resource "google_secret_manager_secret_version" "webhook_hmac" {
  secret      = google_secret_manager_secret.webhook_hmac.id
  secret_data = var.webhook_hmac_secret
}

resource "google_secret_manager_secret" "github_token" {
  secret_id = "${var.name}-github-token"
  replication { auto {} }
}

resource "google_secret_manager_secret_version" "github_token" {
  secret      = google_secret_manager_secret.github_token.id
  secret_data = var.github_token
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

    environment_variables = {
      DBT_HOST        = var.dbt_host
      GITHUB_REPO     = var.github_repo
      CONSUMER_CONFIG = var.consumer_config
      LOG_LEVEL       = var.log_level
    }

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
  }

  depends_on = [
    google_secret_manager_secret_version.dbt_api_token,
    google_secret_manager_secret_version.webhook_hmac,
    google_secret_manager_secret_version.github_token,
    google_secret_manager_secret_iam_member.dbt_api_token,
    google_secret_manager_secret_iam_member.webhook_hmac,
    google_secret_manager_secret_iam_member.github_token,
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
```

**Step 3: Write outputs.tf**

```hcl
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
```

**Step 4: Commit**

```bash
git add modules/gcp/
git commit -m "feat: add GCP Terraform module with Cloud Functions, Secret Manager, and IAM"
```

---

### Task 9: Terraform Azure Module

**Files:**
- Create: `modules/azure/variables.tf`
- Create: `modules/azure/main.tf`
- Create: `modules/azure/outputs.tf`

**Step 1: Write variables.tf**

```hcl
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

variable "tags" {
  description = "Tags to apply to all resources"
  type        = map(string)
  default     = {}
}
```

**Step 2: Write main.tf**

```hcl
locals {
  source_dir = var.source_dir != null ? var.source_dir : "${path.module}/../../src/proxy"
  # Azure names have strict constraints
  clean_name = replace(var.name, "-", "")
}

data "azurerm_client_config" "current" {}

# --- Package source ---

data "archive_file" "proxy" {
  type        = "zip"
  source_dir  = local.source_dir
  output_path = "${path.module}/../../builds/proxy-azure.zip"
}

# --- Storage ---

resource "azurerm_storage_account" "func" {
  name                     = "st${substr(local.clean_name, 0, 20)}"
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
  tags                     = var.tags
}

resource "azurerm_storage_container" "deployments" {
  name                  = "deployments"
  storage_account_id    = azurerm_storage_account.func.id
  container_access_type = "private"
}

resource "azurerm_storage_blob" "proxy" {
  name                   = "proxy-${data.archive_file.proxy.output_md5}.zip"
  storage_account_name   = azurerm_storage_account.func.name
  storage_container_name = azurerm_storage_container.deployments.name
  type                   = "Block"
  source                 = data.archive_file.proxy.output_path
  content_md5            = data.archive_file.proxy.output_md5
}

data "azurerm_storage_account_sas" "func" {
  connection_string = azurerm_storage_account.func.primary_connection_string
  https_only        = true
  start             = "2026-01-01"
  expiry            = "2028-01-01"

  resource_types {
    service   = false
    container = false
    object    = true
  }

  services {
    blob  = true
    queue = false
    table = false
    file  = false
  }

  permissions {
    read    = true
    write   = false
    delete  = false
    list    = false
    add     = false
    create  = false
    update  = false
    process = false
    tag     = false
    filter  = false
  }
}

# --- Key Vault ---

resource "azurerm_key_vault" "proxy" {
  name                      = "kv-${substr(local.clean_name, 0, 20)}"
  resource_group_name       = var.resource_group_name
  location                  = var.location
  tenant_id                 = data.azurerm_client_config.current.tenant_id
  sku_name                  = "standard"
  enable_rbac_authorization = true
  purge_protection_enabled  = false
  tags                      = var.tags
}

resource "azurerm_role_assignment" "deployer_kv" {
  scope                = azurerm_key_vault.proxy.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_key_vault_secret" "dbt_api_token" {
  name         = "dbt-api-token"
  value        = var.dbt_api_token
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

resource "azurerm_key_vault_secret" "webhook_hmac" {
  name         = "webhook-hmac-secret"
  value        = var.webhook_hmac_secret
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

resource "azurerm_key_vault_secret" "github_token" {
  name         = "github-token"
  value        = var.github_token
  key_vault_id = azurerm_key_vault.proxy.id
  depends_on   = [azurerm_role_assignment.deployer_kv]
}

# --- Function App ---

resource "azurerm_service_plan" "proxy" {
  name                = "asp-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "Y1"
  tags                = var.tags
}

resource "azurerm_linux_function_app" "proxy" {
  name                = "func-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  service_plan_id     = azurerm_service_plan.proxy.id

  storage_account_name       = azurerm_storage_account.func.name
  storage_account_access_key = azurerm_storage_account.func.primary_access_key

  identity {
    type = "SystemAssigned"
  }

  site_config {
    application_stack {
      python_version = "3.11"
    }
    ftps_state = "Disabled"
  }

  app_settings = {
    WEBSITE_RUN_FROM_PACKAGE       = "https://${azurerm_storage_account.func.name}.blob.core.windows.net/${azurerm_storage_container.deployments.name}/${azurerm_storage_blob.proxy.name}${data.azurerm_storage_account_sas.func.sas}"
    FUNCTIONS_WORKER_RUNTIME       = "python"
    AzureWebJobsFeatureFlags       = "EnableWorkerIndexing"
    SCM_DO_BUILD_DURING_DEPLOYMENT = "0"

    DBT_HOST        = var.dbt_host
    GITHUB_REPO     = var.github_repo
    CONSUMER_CONFIG = var.consumer_config
    LOG_LEVEL       = var.log_level

    DBT_API_TOKEN          = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.dbt_api_token.versionless_id})"
    DBT_WEBHOOK_HMAC_SECRET = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.webhook_hmac.versionless_id})"
    GITHUB_TOKEN           = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.github_token.versionless_id})"
  }

  tags = var.tags
}

resource "azurerm_role_assignment" "func_kv" {
  scope                = azurerm_key_vault.proxy.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_linux_function_app.proxy.identity[0].principal_id
}
```

**Step 3: Write outputs.tf**

```hcl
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
```

**Step 4: Create Azure-specific host.json for the function**

Create `src/proxy/host.json`:
```json
{
  "version": "2.0",
  "extensionBundle": {
    "id": "Microsoft.Azure.Functions.ExtensionBundle",
    "version": "[4.*, 5.0.0)"
  }
}
```

**Step 5: Commit**

```bash
git add modules/azure/ src/proxy/host.json
git commit -m "feat: add Azure Terraform module with Function App, Key Vault, and managed identity"
```

---

### Task 10: GitHub Composite Action — trigger-dbt-ci

**Files:**
- Create: `.github/actions/trigger-dbt-ci/action.yml`

**Step 1: Write action.yml**

```yaml
name: "Trigger dbt Cloud CI"
description: "Triggers a dbt Cloud CI job from a merge queue event and creates a pending check run"

inputs:
  dbt_token:
    description: "dbt Cloud API token"
    required: true
  dbt_account_id:
    description: "dbt Cloud account ID"
    required: true
  dbt_job_id:
    description: "dbt Cloud job ID"
    required: true
  dbt_host:
    description: "dbt Cloud host URL"
    required: false
    default: "https://cloud.getdbt.com"
  check_name:
    description: "Name for the check run"
    required: false
    default: "dbt Cloud CI"

outputs:
  run_id:
    description: "dbt Cloud run ID"
    value: ${{ steps.trigger.outputs.run_id }}
  check_run_id:
    description: "GitHub check run ID"
    value: ${{ steps.check.outputs.check_run_id }}

runs:
  using: "composite"
  steps:
    - name: Create pending check run
      id: check
      uses: actions/github-script@v7
      with:
        script: |
          const { data: check } = await github.rest.checks.create({
            owner: context.repo.owner,
            repo: context.repo.repo,
            name: '${{ inputs.check_name }}',
            head_sha: context.sha,
            status: 'in_progress',
            started_at: new Date().toISOString(),
            output: {
              title: 'dbt Cloud CI Job Triggered',
              summary: 'Waiting for dbt Cloud to complete the CI job...'
            }
          });
          core.setOutput('check_run_id', check.id);

    - name: Trigger dbt Cloud CI job
      id: trigger
      uses: dbt-labs/dbt-cloud-job-action@v7
      with:
        dbt_cloud_token: ${{ inputs.dbt_token }}
        dbt_cloud_account_id: ${{ inputs.dbt_account_id }}
        dbt_cloud_job_id: ${{ inputs.dbt_job_id }}
        dbt_cloud_url: ${{ inputs.dbt_host }}
        cause: '{"merge_group_sha":"${{ github.sha }}"}'
        git_sha: ${{ github.sha }}
        wait_for_job: "false"
        failure_on_error: "false"
```

**Step 2: Commit**

```bash
git add .github/actions/trigger-dbt-ci/
git commit -m "feat: add trigger-dbt-ci composite action for merge queue events"
```

---

### Task 11: GitHub Composite Action — update-check-run

**Files:**
- Create: `.github/actions/update-check-run/action.yml`

**Step 1: Write action.yml**

```yaml
name: "Update Check Run"
description: "Updates a GitHub check run status based on dbt Cloud job results"

inputs:
  sha:
    description: "Commit SHA to update the check run on"
    required: true
  status:
    description: "Job status (success or failure)"
    required: true
  job_name:
    description: "dbt Cloud job name"
    required: false
    default: "dbt Cloud CI"
  run_id:
    description: "dbt Cloud run ID"
    required: false
  run_url:
    description: "URL to the dbt Cloud run"
    required: false
  check_name:
    description: "Name for the check run"
    required: false
    default: "dbt Cloud CI"

runs:
  using: "composite"
  steps:
    - name: Update check run
      uses: actions/github-script@v7
      with:
        script: |
          const conclusion = '${{ inputs.status }}' === 'success' ? 'success' : 'failure';
          const title = conclusion === 'success'
            ? '${{ inputs.job_name }} succeeded'
            : '${{ inputs.job_name }} failed';

          const summary = [
            `**Job:** ${{ inputs.job_name }}`,
            `**Run ID:** ${{ inputs.run_id }}`,
            `**Status:** ${conclusion}`,
            '${{ inputs.run_url }}' ? `**Details:** [${{ inputs.run_url }}](${{ inputs.run_url }})` : '',
          ].filter(Boolean).join('\n');

          // Find the existing check run by name and SHA
          const { data: { check_runs } } = await github.rest.checks.listForRef({
            owner: context.repo.owner,
            repo: context.repo.repo,
            ref: '${{ inputs.sha }}',
            check_name: '${{ inputs.check_name }}',
          });

          if (check_runs.length > 0) {
            // Update existing check run
            await github.rest.checks.update({
              owner: context.repo.owner,
              repo: context.repo.repo,
              check_run_id: check_runs[0].id,
              status: 'completed',
              conclusion: conclusion,
              completed_at: new Date().toISOString(),
              output: { title, summary }
            });
            core.info(`Updated check run ${check_runs[0].id} to ${conclusion}`);
          } else {
            // Create a new completed check run if none found
            await github.rest.checks.create({
              owner: context.repo.owner,
              repo: context.repo.repo,
              name: '${{ inputs.check_name }}',
              head_sha: '${{ inputs.sha }}',
              status: 'completed',
              conclusion: conclusion,
              completed_at: new Date().toISOString(),
              output: { title, summary }
            });
            core.info(`Created new check run with conclusion ${conclusion}`);
          }
```

**Step 2: Commit**

```bash
git add .github/actions/update-check-run/
git commit -m "feat: add update-check-run composite action for webhook callback"
```

---

### Task 12: GitHub Composite Action — create-failure-issue

**Files:**
- Create: `.github/actions/create-failure-issue/action.yml`

**Step 1: Write action.yml**

```yaml
name: "Create Failure Issue"
description: "Creates a GitHub issue when a dbt Cloud job fails, with optional AI-powered analysis"

inputs:
  run_id:
    description: "dbt Cloud run ID"
    required: true
  job_name:
    description: "dbt Cloud job name"
    required: true
  project_name:
    description: "dbt Cloud project name"
    required: false
  environment_name:
    description: "dbt Cloud environment name"
    required: false
  run_url:
    description: "URL to the dbt Cloud run"
    required: false
  error_message:
    description: "Error message from the run"
    required: false
  dbt_host:
    description: "dbt Cloud host"
    required: false
    default: "cloud.getdbt.com"
  dbt_account_id:
    description: "dbt Cloud account ID"
    required: false
  dbt_token:
    description: "dbt Cloud API token (for AI analysis)"
    required: false
  ai_provider:
    description: "AI provider for failure analysis (claude, openai, none)"
    required: false
    default: "none"
  ai_api_key:
    description: "API key for the AI provider"
    required: false
  issue_labels:
    description: "Comma-separated list of labels for the issue"
    required: false
    default: "dbt-cloud,automated"

outputs:
  issue_url:
    description: "URL of the created issue"
    value: ${{ steps.create-issue.outputs.issue_url }}
  issue_number:
    description: "Number of the created issue"
    value: ${{ steps.create-issue.outputs.issue_number }}

runs:
  using: "composite"
  steps:
    - name: Analyze failure with AI
      id: ai-analysis
      if: inputs.ai_provider != 'none' && inputs.ai_api_key != ''
      shell: bash
      env:
        AI_PROVIDER: ${{ inputs.ai_provider }}
        AI_API_KEY: ${{ inputs.ai_api_key }}
        DBT_HOST: ${{ inputs.dbt_host }}
        DBT_ACCOUNT_ID: ${{ inputs.dbt_account_id }}
        DBT_TOKEN: ${{ inputs.dbt_token }}
        RUN_ID: ${{ inputs.run_id }}
        JOB_NAME: ${{ inputs.job_name }}
        ERROR_MESSAGE: ${{ inputs.error_message }}
      run: |
        if [ "$AI_PROVIDER" = "claude" ]; then
          # Use Claude API with dbt Cloud MCP server for analysis
          ANALYSIS=$(curl -s https://api.anthropic.com/v1/messages \
            -H "x-api-key: $AI_API_KEY" \
            -H "anthropic-version: 2023-06-01" \
            -H "content-type: application/json" \
            -d "{
              \"model\": \"claude-sonnet-4-6\",
              \"max_tokens\": 1024,
              \"messages\": [{
                \"role\": \"user\",
                \"content\": \"A dbt Cloud job '${JOB_NAME}' (run ID: ${RUN_ID}) failed with error: ${ERROR_MESSAGE}. Please analyze this failure and suggest potential fixes. Be concise and actionable.\"
              }]
            }" | jq -r '.content[0].text // "Analysis unavailable"')
          echo "ANALYSIS<<EOF" >> $GITHUB_OUTPUT
          echo "$ANALYSIS" >> $GITHUB_OUTPUT
          echo "EOF" >> $GITHUB_OUTPUT
        elif [ "$AI_PROVIDER" = "openai" ]; then
          ANALYSIS=$(curl -s https://api.openai.com/v1/chat/completions \
            -H "Authorization: Bearer $AI_API_KEY" \
            -H "Content-Type: application/json" \
            -d "{
              \"model\": \"gpt-4o\",
              \"max_tokens\": 1024,
              \"messages\": [{
                \"role\": \"user\",
                \"content\": \"A dbt Cloud job '${JOB_NAME}' (run ID: ${RUN_ID}) failed with error: ${ERROR_MESSAGE}. Please analyze this failure and suggest potential fixes. Be concise and actionable.\"
              }]
            }" | jq -r '.choices[0].message.content // "Analysis unavailable"')
          echo "ANALYSIS<<EOF" >> $GITHUB_OUTPUT
          echo "$ANALYSIS" >> $GITHUB_OUTPUT
          echo "EOF" >> $GITHUB_OUTPUT
        fi

    - name: Create GitHub issue
      id: create-issue
      uses: actions/github-script@v7
      env:
        AI_ANALYSIS: ${{ steps.ai-analysis.outputs.ANALYSIS }}
      with:
        script: |
          const labels = '${{ inputs.issue_labels }}'.split(',').map(l => l.trim()).filter(Boolean);
          const aiAnalysis = process.env.AI_ANALYSIS;

          let body = [
            `## dbt Cloud Job Failure`,
            ``,
            `| Field | Value |`,
            `|-------|-------|`,
            `| **Job** | ${{ inputs.job_name }} |`,
            `| **Run ID** | ${{ inputs.run_id }} |`,
            `| **Project** | ${{ inputs.project_name || 'N/A' }} |`,
            `| **Environment** | ${{ inputs.environment_name || 'N/A' }} |`,
            `| **Error** | ${{ inputs.error_message || 'Unknown' }} |`,
            `| **Run URL** | ${{ inputs.run_url || 'N/A' }} |`,
            ``,
          ];

          if (aiAnalysis) {
            body.push(`## AI Analysis`, ``, aiAnalysis, ``);
          }

          body.push(
            `---`,
            `*This issue was automatically created by the dbt Cloud webhook proxy.*`
          );

          const { data: issue } = await github.rest.issues.create({
            owner: context.repo.owner,
            repo: context.repo.repo,
            title: `[dbt Cloud] Job failure: ${{ inputs.job_name }} (Run #${{ inputs.run_id }})`,
            body: body.join('\n'),
            labels: labels,
          });

          core.setOutput('issue_url', issue.html_url);
          core.setOutput('issue_number', issue.number);
          core.info(`Created issue #${issue.number}: ${issue.html_url}`);
```

**Step 2: Commit**

```bash
git add .github/actions/create-failure-issue/
git commit -m "feat: add create-failure-issue composite action with pluggable AI analysis"
```

---

### Task 13: Example Workflow Files

**Files:**
- Create: `examples/workflows/merge-queue-ci.yml`
- Create: `examples/workflows/dbt-cloud-update-check.yml`
- Create: `examples/workflows/dbt-cloud-create-issue.yml`

**Step 1: Write merge-queue-ci.yml**

```yaml
# Example: Add this workflow to your repository
# .github/workflows/merge-queue-ci.yml
name: Merge Queue — dbt Cloud CI

on:
  merge_group:
    types: [checks_requested]

permissions:
  checks: write
  contents: read

jobs:
  trigger-dbt-ci:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Trigger dbt Cloud CI
        uses: b-per/tf-dbt-webhooks/.github/actions/trigger-dbt-ci@main
        with:
          dbt_token: ${{ secrets.DBT_TOKEN }}
          dbt_account_id: ${{ secrets.DBT_ACCOUNT_ID }}
          dbt_job_id: ${{ vars.DBT_CI_JOB_ID }}
          dbt_host: ${{ vars.DBT_HOST }}
```

**Step 2: Write dbt-cloud-update-check.yml**

```yaml
# Example: Add this workflow to your repository
# .github/workflows/dbt-cloud-update-check.yml
name: dbt Cloud — Update Check Run

on:
  workflow_dispatch:
    inputs:
      sha:
        description: "Commit SHA"
        required: true
        type: string
      status:
        description: "Job status (success/failure)"
        required: true
        type: string
      job_name:
        description: "dbt Cloud job name"
        required: false
        type: string
        default: "dbt Cloud CI"
      run_id:
        description: "dbt Cloud run ID"
        required: false
        type: string
      run_url:
        description: "URL to dbt Cloud run"
        required: false
        type: string

permissions:
  checks: write

jobs:
  update-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Update check run
        uses: b-per/tf-dbt-webhooks/.github/actions/update-check-run@main
        with:
          sha: ${{ inputs.sha }}
          status: ${{ inputs.status }}
          job_name: ${{ inputs.job_name }}
          run_id: ${{ inputs.run_id }}
          run_url: ${{ inputs.run_url }}
```

**Step 3: Write dbt-cloud-create-issue.yml**

```yaml
# Example: Add this workflow to your repository
# .github/workflows/dbt-cloud-create-issue.yml
name: dbt Cloud — Create Failure Issue

on:
  workflow_dispatch:
    inputs:
      run_id:
        description: "dbt Cloud run ID"
        required: true
        type: string
      job_name:
        description: "dbt Cloud job name"
        required: true
        type: string
      project_name:
        description: "dbt Cloud project name"
        required: false
        type: string
      environment_name:
        description: "dbt Cloud environment name"
        required: false
        type: string
      run_url:
        description: "URL to dbt Cloud run"
        required: false
        type: string
      error_message:
        description: "Error message"
        required: false
        type: string

permissions:
  issues: write

jobs:
  create-issue:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Create failure issue
        uses: b-per/tf-dbt-webhooks/.github/actions/create-failure-issue@main
        with:
          run_id: ${{ inputs.run_id }}
          job_name: ${{ inputs.job_name }}
          project_name: ${{ inputs.project_name }}
          environment_name: ${{ inputs.environment_name }}
          run_url: ${{ inputs.run_url }}
          error_message: ${{ inputs.error_message }}
          ai_provider: claude
          ai_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          dbt_token: ${{ secrets.DBT_TOKEN }}
          dbt_account_id: ${{ secrets.DBT_ACCOUNT_ID }}
```

**Step 4: Commit**

```bash
git add examples/
git commit -m "feat: add example workflow files for merge queue CI and failure issue creation"
```

---

### Task 14: README with Mermaid Diagrams

**Files:**
- Create: `README.md`

**Step 1: Write README.md**

The README should include:
- Project overview
- Two mermaid sequence diagrams (merge queue flow, failure issue flow)
- Architecture overview mermaid diagram
- Module usage examples for AWS, GCP, Azure
- GitHub Actions setup instructions
- Configuration reference

Key sections:

```markdown
# dbt Cloud Webhook Proxy

Terraform modules and GitHub Actions for routing dbt Cloud webhook events
to configurable consumers. Supports AWS, GCP, and Azure.

## Architecture

(mermaid C4/flowchart diagram showing: dbt Cloud → Proxy → GitHub Actions)

## Flows

### Merge Queue CI

(mermaid sequence diagram from design doc)

### Job Failure → GitHub Issue

(mermaid sequence diagram from design doc)

## Quick Start

### AWS Example

(terraform example calling modules/aws + modules/core)

### GCP Example

(terraform example calling modules/gcp + modules/core)

### Azure Example

(terraform example calling modules/azure + modules/core)

## GitHub Actions Setup

(instructions for adding workflows)

## Configuration

(consumer_routes reference)
```

Full content to be written during implementation.

**Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add README with architecture diagrams and usage examples"
```

---

### Task 15: Validate Terraform Modules

**Step 1: Run terraform fmt on all modules**

```bash
cd modules/core && terraform fmt
cd ../aws && terraform fmt
cd ../gcp && terraform fmt
cd ../azure && terraform fmt
```

**Step 2: Run terraform validate on each module**

```bash
cd modules/core && terraform init -backend=false && terraform validate
cd ../aws && terraform init -backend=false && terraform validate
cd ../gcp && terraform init -backend=false && terraform validate
cd ../azure && terraform init -backend=false && terraform validate
```

**Step 3: Fix any issues and commit**

```bash
git add -A
git commit -m "chore: format and validate all Terraform modules"
```

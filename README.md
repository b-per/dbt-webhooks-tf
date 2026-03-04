# dbt Cloud Webhook Proxy

Terraform modules and GitHub Actions for routing dbt Cloud webhook events to configurable consumers. Supports AWS, GCP, and Azure.

## Architecture

```mermaid
graph LR
    dbt[dbt Cloud] -->|webhook| proxy[Webhook Proxy<br/>Serverless Function]
    proxy -->|workflow_dispatch| gh[GitHub Actions]
    gh -->|check run / issue| repo[GitHub Repository]

    subgraph Cloud Provider
        proxy
        secrets[Secret Manager]
        proxy -.->|reads| secrets
    end

    subgraph Terraform
        core[modules/core] -->|creates| dbt
        cloud[modules/aws / gcp / azure] -->|deploys| proxy
        core -->|sets| secrets
    end
```

## Flows

### Flow 1: Merge Queue CI

When a PR enters the GitHub merge queue, a dbt Cloud CI job is triggered. When it completes, the proxy updates the merge queue's check run status.

```mermaid
sequenceDiagram
    participant MQ as GitHub Merge Queue
    participant GA1 as trigger-dbt-ci Action
    participant dbt as dbt Cloud
    participant Proxy as Webhook Proxy
    participant GA2 as update-check-run Action

    MQ->>GA1: merge_group event
    GA1->>GA1: Create pending check run on merge group SHA
    GA1->>dbt: Trigger CI job (fire-and-forget)<br/>cause={"merge_group_sha": "abc123"}
    Note over GA1: Action completes, does not wait

    dbt->>dbt: Run CI job
    dbt->>Proxy: job.run.completed webhook
    Proxy->>Proxy: Verify HMAC
    Proxy->>Proxy: Match route (job.run.completed + job_id)
    Proxy->>dbt: GET /runs/{id} — parse cause field
    Proxy->>GA2: workflow_dispatch<br/>inputs: sha, status, job_name, details
    GA2->>GA2: Update check run on merge group SHA (success/failure)
    MQ->>MQ: Sees check result, merges or removes PR
```

### Flow 2: Job Failure — GitHub Issue

When any dbt Cloud job fails, the proxy triggers a GitHub Action that creates an issue with optional AI-powered analysis.

```mermaid
sequenceDiagram
    participant dbt as dbt Cloud (any job)
    participant Proxy as Webhook Proxy
    participant GA as create-failure-issue Action
    participant AI as AI Provider (Claude / OpenAI)
    participant GH as GitHub Issues

    dbt->>Proxy: job.run.errored webhook
    Proxy->>Proxy: Verify HMAC
    Proxy->>Proxy: Match route (job.run.errored, all jobs)
    Proxy->>dbt: GET /runs/{id} — run details
    Proxy->>GA: workflow_dispatch<br/>inputs: run_id, job_name, project, error details
    GA->>AI: Analyze failure
    AI->>GA: Return analysis
    GA->>GH: Create issue with AI analysis
```

## Quick Start

### Prerequisites

- Terraform >= 1.0
- A dbt Cloud account with API access
- A GitHub repository
- Cloud provider credentials (AWS, GCP, or Azure)

### AWS Example

```hcl
module "proxy" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/aws"

  name        = "dbt-webhook-proxy"
  dbt_api_token   = var.dbt_api_token
  dbt_host        = var.dbt_host
  github_token    = var.github_token
  github_repo     = "my-org/my-repo"
  consumer_config = module.core.consumer_config
  webhook_hmac_secret = module.core.webhook_hmac_secret

  consumer_env_vars = { SPLUNK_HEC_URL = var.splunk_hec_url }
  consumer_secrets  = { SPLUNK_HEC_TOKEN = var.splunk_hec_token }
}

module "core" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/core"

  dbt_account_id     = 12345
  dbt_project_id     = 67890
  dbt_environment_id = 11111
  dbt_api_token      = var.dbt_api_token
  dbt_host           = var.dbt_host

  github_repo_owner = "my-org"
  github_repo_name  = "my-repo"
  github_token      = var.github_token

  proxy_url = module.proxy.proxy_url
}
```

### GCP Example

```hcl
module "proxy" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/gcp"

  name        = "dbt-webhook-proxy"
  project_id  = "my-gcp-project"
  region      = "us-central1"
  dbt_api_token   = var.dbt_api_token
  dbt_host        = var.dbt_host
  github_token    = var.github_token
  github_repo     = "my-org/my-repo"
  consumer_config = module.core.consumer_config
  webhook_hmac_secret = module.core.webhook_hmac_secret

  consumer_env_vars = { SPLUNK_HEC_URL = var.splunk_hec_url }
  consumer_secrets  = { SPLUNK_HEC_TOKEN = var.splunk_hec_token }
}

module "core" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/core"

  dbt_account_id     = 12345
  dbt_project_id     = 67890
  dbt_environment_id = 11111
  dbt_api_token      = var.dbt_api_token
  dbt_host           = var.dbt_host

  github_repo_owner = "my-org"
  github_repo_name  = "my-repo"
  github_token      = var.github_token

  proxy_url = module.proxy.proxy_url
}
```

### Azure Example

```hcl
module "proxy" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/azure"

  name                = "dbt-webhook-proxy"
  resource_group_name = "my-resource-group"
  location            = "eastus"
  dbt_api_token   = var.dbt_api_token
  dbt_host        = var.dbt_host
  github_token    = var.github_token
  github_repo     = "my-org/my-repo"
  consumer_config = module.core.consumer_config
  webhook_hmac_secret = module.core.webhook_hmac_secret

  consumer_env_vars = { SPLUNK_HEC_URL = var.splunk_hec_url }
  consumer_secrets  = { SPLUNK_HEC_TOKEN = var.splunk_hec_token }
}

module "core" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/core"

  dbt_account_id     = 12345
  dbt_project_id     = 67890
  dbt_environment_id = 11111
  dbt_api_token      = var.dbt_api_token
  dbt_host           = var.dbt_host

  github_repo_owner = "my-org"
  github_repo_name  = "my-repo"
  github_token      = var.github_token

  proxy_url = module.proxy.proxy_url
}
```

## GitHub Actions Setup

After deploying the Terraform modules, add the example workflow files to your repository:

1. **Copy workflows** from [`examples/workflows/`](examples/workflows/) to your repo's `.github/workflows/`
2. **Verify secrets** — the Terraform core module automatically sets `DBT_TOKEN`, `DBT_ACCOUNT_ID`, `DBT_CI_JOB_ID`, and `DBT_HOST` in your repository
3. **For AI analysis** (optional) — add `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` to your repository secrets

### Required Permissions

| Workflow | Permission |
|----------|-----------|
| `merge-queue-ci.yml` | `checks: write`, `contents: read` |
| `dbt-cloud-update-check.yml` | `checks: write` |
| `dbt-cloud-create-issue.yml` | `issues: write` |

## Consumer Routing

The proxy routes events based on a JSON config passed as an environment variable. The core module generates sensible defaults:

```json
{
  "routes": [
    {
      "event_type": "job.run.completed",
      "job_ids": [123],
      "consumer": "github",
      "action": "update_check_run"
    },
    {
      "event_type": "job.run.errored",
      "job_ids": [],
      "consumer": "github",
      "action": "create_failure_issue"
    }
  ]
}
```

- `job_ids: []` matches all jobs
- `job_ids: [123]` matches only job 123 (resolved from Terraform state)
- Multiple routes can match a single event
- Override defaults by setting the `consumer_routes` variable in the core module

### Available Consumers

| Consumer | Action | Env Vars (secret) | Env Vars (plain) | Description |
|----------|--------|--------------------|-------------------|-------------|
| `github` | `update_check_run` | — | — | Updates a GitHub check run (for merge queue CI flow) |
| `github` | `create_failure_issue` | — | — | Creates a GitHub issue with optional AI analysis |
| `splunk` | `send_model_info` | `SPLUNK_HEC_TOKEN` | `SPLUNK_HEC_URL` | Sends per-model execution data to Splunk HEC via Discovery API |
| `datadog` | `send_model_info` | `DATADOG_API_KEY` | `DATADOG_SITE` | Sends per-model execution data to Datadog Logs API |
| `pagerduty` | `create_incident` | `PAGERDUTY_ROUTING_KEY` | — | Creates a PagerDuty incident, dedup by run ID |
| `slack` | `post_run_summary` | `SLACK_WEBHOOK_URL` | — | Posts a Block Kit message to a Slack channel |
| `teams` | `post_run_summary` | `TEAMS_WEBHOOK_URL` | — | Posts an Adaptive Card to a Teams channel |

### Consumer Configuration

Consumers beyond GitHub require additional credentials passed via `consumer_secrets` (sensitive values stored in the cloud provider's secret manager) and `consumer_env_vars` (plain-text environment variables). Only include the env vars for the consumers you actually use — you can enable one, several, or all of them. Each consumer only needs its own env vars (see the table above).

#### Example: Slack + PagerDuty only

```hcl
module "proxy" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/aws"
  # ... other vars ...

  consumer_secrets = {
    SLACK_WEBHOOK_URL     = var.slack_webhook_url
    PAGERDUTY_ROUTING_KEY = var.pagerduty_routing_key
  }
}

module "core" {
  # ... other vars ...

  consumer_routes = [
    {
      event_type = "job.run.completed"
      job_ids    = []
      consumer   = "slack"
      action     = "post_run_summary"
    },
    {
      event_type = "job.run.errored"
      job_ids    = []
      consumer   = "pagerduty"
      action     = "create_incident"
    },
  ]
}
```

#### Example: all consumers

```hcl
module "proxy" {
  source = "github.com/b-per/tf-dbt-webhooks//modules/aws"
  # ... other vars ...

  consumer_env_vars = {
    SPLUNK_HEC_URL = "https://splunk.example.com:8088/services/collector"
    DATADOG_SITE   = "datadoghq.com"
  }

  consumer_secrets = {
    SPLUNK_HEC_TOKEN      = var.splunk_hec_token
    DATADOG_API_KEY       = var.datadog_api_key
    SLACK_WEBHOOK_URL     = var.slack_webhook_url
    TEAMS_WEBHOOK_URL     = var.teams_webhook_url
    PAGERDUTY_ROUTING_KEY = var.pagerduty_routing_key
  }
}

module "core" {
  # ... other vars ...

  consumer_routes = [
    {
      event_type = "job.run.completed"
      job_ids    = []
      consumer   = "splunk"
      action     = "send_model_info"
    },
    {
      event_type = "job.run.completed"
      job_ids    = []
      consumer   = "datadog"
      action     = "send_model_info"
    },
    {
      event_type = "job.run.errored"
      job_ids    = []
      consumer   = "pagerduty"
      action     = "create_incident"
    },
    {
      event_type = "job.run.completed"
      job_ids    = []
      consumer   = "slack"
      action     = "post_run_summary"
    },
  ]
}
```

## Modules Reference

| Module | Description |
|--------|-------------|
| [`modules/core`](modules/core) | dbt Cloud CI job, webhook, GitHub repository secrets |
| [`modules/aws`](modules/aws) | AWS Lambda + API Gateway + Secrets Manager |
| [`modules/gcp`](modules/gcp) | GCP Cloud Functions + Secret Manager |
| [`modules/azure`](modules/azure) | Azure Functions + Key Vault |

## Actions Reference

| Action | Trigger | Description |
|--------|---------|-------------|
| [`trigger-dbt-ci`](.github/actions/trigger-dbt-ci) | `merge_group` | Triggers dbt Cloud CI job, creates pending check run |
| [`update-check-run`](.github/actions/update-check-run) | `workflow_dispatch` | Updates check run status from webhook callback |
| [`create-failure-issue`](.github/actions/create-failure-issue) | `workflow_dispatch` | Creates GitHub issue with optional AI analysis |

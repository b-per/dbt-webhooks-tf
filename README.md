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
- A compatible provider version. Each module bounds its provider at the next
  major, so a root configuration pinned outside these ranges will fail to
  resolve rather than silently deploying against an untested schema:

  | Module | Provider | Constraint |
  |--------|----------|------------|
  | `aws` | `hashicorp/aws` | `>= 5.0, < 7.0` |
  | `gcp` | `hashicorp/google` | `>= 6.0, < 8.0` |
  | `azure` | `hashicorp/azurerm` | `>= 4.0, < 5.0` |
  | `core` | `dbt-labs/dbtcloud`, `integrations/github` | `~> 1.0`, `~> 6.0` |

  The azurerm bound is the one most likely to bite: the module is written
  against the 4.x storage schema, and 5.x replaced
  `storage_account_name`/`storage_container_name` on `azurerm_storage_blob`
  with `storage_container_id`. Migrating to azurerm 5.x is outstanding work.
- Python 3 and `pip` on the machine running `terraform apply` — the AWS and
  Azure modules vendor the proxy's dependencies into the deployment package via
  [`scripts/build-package.sh`](scripts/build-package.sh), because neither
  platform installs `requirements.txt` for you. GCP's buildpack does, so that
  module only stages the source.

### Bootstrap: the HMAC secret needs two applies

dbt Cloud generates the webhook's HMAC secret when the webhook is created, and
creating the webhook requires the proxy's URL. The proxy in turn needs the
secret to validate incoming requests. That ordering cannot be satisfied in a
single pass, so the first apply deploys a proxy that has no usable secret yet:

1. **First apply.** The function and the dbt Cloud webhook are both created.
   `module.core.webhook_hmac_secret` is now known, but the deployed function is
   still holding a placeholder, so it rejects every request with `401`.
2. **Second apply.** The secret is written to the cloud provider's secret store
   and picked up by the function.

```bash
terraform apply   # creates the function and the webhook
terraform apply   # propagates the generated HMAC secret
```

Both applies are run from the same configuration — no `-target` needed. The
modules deliberately avoid making the function depend on the HMAC secret's
value, which would otherwise be a dependency cycle.

The proxy **fails closed** throughout: with no secret configured it returns
`500`, and with the placeholder it returns `401`. It never accepts an unsigned
request. On AWS and GCP the new value is picked up on the next cold start; on
Azure, restart the Function App if you do not want to wait.

### AWS Example

```hcl
module "proxy" {
  source = "github.com/b-per/dbt-webhooks-tf//modules/aws"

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
  source = "github.com/b-per/dbt-webhooks-tf//modules/core"

  dbt_account_id     = 12345
  dbt_project_id     = 67890
  dbt_environment_id = 11111
  # Required: the default ci_job_commands use state:modified+ comparison.
  ci_deferring_environment_id = 22222
  dbt_api_token      = var.dbt_api_token
  dbt_host           = var.dbt_host

  github_repo_name  = "my-repo"
  github_token      = var.github_token

  proxy_url = module.proxy.proxy_url
}
```

### GCP Example

```hcl
module "proxy" {
  source = "github.com/b-per/dbt-webhooks-tf//modules/gcp"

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
  source = "github.com/b-per/dbt-webhooks-tf//modules/core"

  dbt_account_id     = 12345
  dbt_project_id     = 67890
  dbt_environment_id = 11111
  # Required: the default ci_job_commands use state:modified+ comparison.
  ci_deferring_environment_id = 22222
  dbt_api_token      = var.dbt_api_token
  dbt_host           = var.dbt_host

  github_repo_name  = "my-repo"
  github_token      = var.github_token

  proxy_url = module.proxy.proxy_url
}
```

### Azure Example

```hcl
module "proxy" {
  source = "github.com/b-per/dbt-webhooks-tf//modules/azure"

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
  source = "github.com/b-per/dbt-webhooks-tf//modules/core"

  dbt_account_id     = 12345
  dbt_project_id     = 67890
  dbt_environment_id = 11111
  # Required: the default ci_job_commands use state:modified+ comparison.
  ci_deferring_environment_id = 22222
  dbt_api_token      = var.dbt_api_token
  dbt_host           = var.dbt_host

  github_repo_name  = "my-repo"
  github_token      = var.github_token

  proxy_url = module.proxy.proxy_url
}
```

## GitHub Actions Setup

After deploying the Terraform modules, add the example workflow files to your repository:

1. **Copy workflows** from [`examples/workflows/`](examples/workflows/) to your repo's `.github/workflows/`
2. **Verify secrets** — the Terraform core module automatically sets `DBT_TOKEN`, `DBT_ACCOUNT_ID`, `DBT_CI_JOB_ID`, and `DBT_HOST` in your repository
3. **For AI analysis** (optional) — add `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` to your repository secrets, then set `ai_provider` and `ai_api_key` on the
   `create-failure-issue` action. See below — the analysis needs more than the API key.

### AI failure analysis

The `create-failure-issue` action can attach a root-cause analysis to the issue.
It runs [dbt-mcp](https://github.com/dbt-labs/dbt-mcp) via
[pydantic-ai](https://ai.pydantic.dev/), so the model can call
`get_job_run_error` and read the compiled SQL and logs rather than guessing from
the error string.

| Input | Required | Notes |
|-------|----------|-------|
| `ai_provider` | yes | `claude`, `openai`, or `none` (default) |
| `ai_api_key` | yes | Skipped entirely if empty, so analysis is opt-in |
| `dbt_token` | yes | dbt Cloud API token |
| `dbt_account_id` | **yes** | dbt-mcp resolves the run through the Admin API and cannot work without it |
| `ai_model` | no | Override the pydantic-ai model string, e.g. `anthropic:claude-opus-5` |
| `pydantic_ai_spec` | no | **Pin this.** Defaults to an unpinned `pydantic-ai-slim[mcp,openai,anthropic]` |
| `dbt_prod_env_id` | no | dbt Cloud production environment ID |

Two things worth knowing before you enable it:

- **Pin `pydantic_ai_spec` to an exact version.** The default is unpinned, so an
  upstream release can change the MCP API shape and break analysis with no
  change on your side. The action tolerates both known shapes (`toolsets=` and
  `mcp_servers=` + `run_mcp_servers()`) by inspecting the installed signature,
  but that is a compatibility shim, not a substitute for a pin.
- **Failures are non-fatal but visible.** If analysis fails the issue is still
  created, with the cause recorded in the body and surfaced as a `::warning::`
  annotation. It does not silently degrade.

### Required Permissions

| Workflow | Permission |
|----------|-----------|
| `merge-queue-ci.yml` | `checks: write`, `contents: read` |
| `dbt-cloud-update-check.yml` | `checks: write`, `contents: read` |
| `dbt-cloud-create-issue.yml` | `issues: write`, `contents: read` |

Values reaching these workflows (job names, error messages) originate from dbt
Cloud webhook payloads, so the actions pass them to `actions/github-script` via
`env:` and read them from `process.env` rather than interpolating them into the
script body — otherwise a job name containing a backtick or `${...}` would
execute in a step holding a write-scoped token.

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
| `datadog` | `send_model_info` | `DATADOG_API_KEY` | `DATADOG_SITE` | Sends per-model execution data to Datadog Logs API (see log shape below) |
| `pagerduty` | `create_incident` | `PAGERDUTY_ROUTING_KEY` | — | Creates a PagerDuty incident, dedup by run ID |
| `slack` | `post_run_summary` | `SLACK_WEBHOOK_URL` | — | Posts a Block Kit message to a Slack channel |
| `teams` | `post_run_summary` | `TEAMS_WEBHOOK_URL` | — | Posts an Adaptive Card to a Teams channel |

Both `send_model_info` consumers batch their requests (Splunk 100 events per HEC
request, Datadog 500 per Logs request), so a project with hundreds of models
does not exhaust the function timeout.

#### Datadog log shape

The Logs intake expects `message` to be a string, so each model is sent twice:
once serialised into `message`, and once as structured attributes under `dbt`.
Query the `dbt` attributes — `message` is for display only.

```json
{
  "ddsource": "dbt-cloud",
  "ddtags": "job_id:123,run_id:456",
  "service": "dbt-cloud",
  "hostname": "cloud.getdbt.com",
  "message": "{\"name\": \"orders\", \"status\": \"success\", ...}",
  "dbt": {
    "name": "orders",
    "uniqueId": "model.project.orders",
    "status": "success",
    "executionTime": 60.0,
    "jobName": "Daily Build",
    "projectName": "Analytics",
    "environmentName": "Production",
    "runStatus": "Success"
  }
}
```

### Consumer Configuration

Consumers beyond GitHub require additional credentials passed via `consumer_secrets` (sensitive values stored in the cloud provider's secret manager) and `consumer_env_vars` (plain-text environment variables). Only include the env vars for the consumers you actually use — you can enable one, several, or all of them. Each consumer only needs its own env vars (see the table above).

#### Example: Slack + PagerDuty only

```hcl
module "proxy" {
  source = "github.com/b-per/dbt-webhooks-tf//modules/aws"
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
  source = "github.com/b-per/dbt-webhooks-tf//modules/aws"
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

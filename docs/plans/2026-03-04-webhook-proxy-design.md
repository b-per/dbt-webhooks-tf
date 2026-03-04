# dbt Cloud Webhook Proxy — Design Document

**Date:** 2026-03-04
**Status:** Approved

## Overview

A multi-cloud Terraform-managed system that receives dbt Cloud webhook events, verifies them, and routes them to configurable consumers. The first consumer is GitHub, supporting two use cases:

1. **Merge queue CI** — dbt Cloud CI job results update GitHub merge queue check runs
2. **Job failure issues** — Failed dbt Cloud jobs automatically create GitHub issues with AI-powered analysis

## Architecture

### Repository Structure

```
tf-dbt-webhooks/
├── modules/
│   ├── core/                     # dbt Cloud + GitHub resources
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   └── outputs.tf
│   ├── aws/                      # Lambda + API Gateway + Secrets Manager
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   └── outputs.tf
│   ├── gcp/                      # Cloud Functions + Secret Manager
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   └── outputs.tf
│   └── azure/                    # Azure Functions + Key Vault
│       ├── main.tf
│       ├── variables.tf
│       └── outputs.tf
├── src/
│   └── proxy/
│       ├── handler.py            # Entry point (HMAC verify, route events)
│       ├── config.py             # Consumer routing config
│       ├── dbt_cloud.py          # dbt Cloud API client
│       ├── consumers/
│       │   ├── __init__.py
│       │   └── github.py         # GitHub consumer (workflow_dispatch)
│       └── requirements.txt
├── .github/
│   └── actions/
│       ├── trigger-dbt-ci/       # merge_group → trigger dbt CI + pending check
│       │   └── action.yml
│       ├── update-check-run/     # workflow_dispatch → update check run status
│       │   └── action.yml
│       └── create-failure-issue/ # workflow_dispatch → create issue + AI analysis
│           └── action.yml
├── examples/
│   └── workflows/                # Example workflow files showing usage
└── README.md                     # With mermaid diagrams
```

### Proxy (Python)

The proxy is a stateless serverless function deployed on any of the 3 hyperscalers.

**Request flow:**
1. Receive dbt Cloud webhook POST
2. Verify HMAC signature (`Authorization` header = SHA256 HMAC of body with secret)
3. Parse event type from payload
4. Match against consumer routing config
5. For each matched route, call the consumer handler with event payload

**Consumer routing config** is a JSON env var (`CONSUMER_CONFIG`) assembled by Terraform:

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
- Multiple routes can match a single event
- Job IDs are resolved from Terraform state (e.g. `module.core.ci_job_id`), never hardcoded

**dbt Cloud API client** (`dbt_cloud.py`):
- Fetches run details via `GET /api/v2/accounts/{id}/runs/{run_id}/`
- Extracts the `cause` field (JSON-encoded context from the triggering GitHub Action)
- Used by consumers that need additional context (e.g. merge group SHA)

**GitHub consumer** (`consumers/github.py`):
- Triggers GitHub Actions via `workflow_dispatch` REST API
- Passes context as workflow inputs (SHA, run status, job name, error details, etc.)

### Secrets

All secrets are stored in the cloud provider's secret manager. The function reads secrets **by name at runtime**, not at deploy time. This avoids circular dependencies.

**Secrets in cloud secret manager (managed by Terraform):**
- `dbt_api_token` — for the proxy to call dbt Cloud API
- `dbt_webhook_hmac_secret` — from webhook creation, for HMAC verification
- `github_token` — for the proxy to trigger `workflow_dispatch`

**GitHub repo secrets (managed by Terraform via `github` provider):**
- `DBT_TOKEN` — for `dbt-cloud-job-action`
- `DBT_ACCOUNT_ID` — for API calls
- `ANTHROPIC_API_KEY` (or equivalent) — for AI-powered failure analysis (user-provided)

## Flows

### Flow 1: Merge Queue CI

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
    Proxy->>dbt: GET /runs/{id} → parse cause field
    Proxy->>GA2: workflow_dispatch<br/>inputs: sha, status, job_name, details
    GA2->>GA2: Update check run on merge group SHA (success/failure)
    MQ->>MQ: Sees check result, merges or removes PR
```

**Details:**
- `trigger-dbt-ci` uses `dbt-labs/dbt-cloud-job-action@v7` with no wait
- The `cause` field carries `{"merge_group_sha": "<sha>"}` as JSON
- The proxy is stateless — it calls dbt Cloud API to get the `cause` field and extract the SHA
- `update-check-run` receives the SHA and status via `workflow_dispatch` inputs

### Flow 2: Job Failure → GitHub Issue

```mermaid
sequenceDiagram
    participant dbt as dbt Cloud (any job)
    participant Proxy as Webhook Proxy
    participant GA as create-failure-issue Action
    participant AI as Claude API + dbt MCP Server
    participant GH as GitHub Issues

    dbt->>Proxy: job.run.errored webhook
    Proxy->>Proxy: Verify HMAC
    Proxy->>Proxy: Match route (job.run.errored, all jobs)
    Proxy->>dbt: GET /runs/{id} → run details
    Proxy->>GA: workflow_dispatch<br/>inputs: run_id, job_name, project, error details
    GA->>AI: Analyze failure via dbt MCP server
    AI->>dbt: Fetch run_results, model info, logs via MCP
    AI->>GA: Return analysis
    GA->>GH: Create issue with AI analysis
```

**Details:**
- The webhook is created for all jobs (no `job_ids` filter)
- Filtering happens in the proxy config (route matching)
- The AI analysis step is pluggable: defaults to Claude + dbt MCP server, but users can swap to OpenAI or skip AI analysis entirely
- The composite action accepts inputs for AI provider and API key secret name

## Terraform Module Interfaces

### `modules/core`

**Inputs:**
| Variable | Type | Description |
|----------|------|-------------|
| `dbt_account_id` | `number` | dbt Cloud account ID |
| `dbt_project_id` | `number` | dbt Cloud project ID |
| `dbt_environment_id` | `number` | dbt Cloud CI environment ID |
| `dbt_host` | `string` | dbt Cloud host (default: `cloud.getdbt.com`) |
| `dbt_api_token` | `string` (sensitive) | dbt Cloud API token |
| `github_repo_owner` | `string` | GitHub repository owner |
| `github_repo_name` | `string` | GitHub repository name |
| `github_token` | `string` (sensitive) | GitHub token |
| `proxy_url` | `string` | Proxy function URL (from cloud module) |
| `consumer_routes` | `list(object)` | Consumer routing configuration |

**Creates:**
- dbt Cloud CI job
- dbt Cloud webhook(s) pointing to `proxy_url`
- GitHub repository secrets via `github` provider

**Outputs:**
- `ci_job_id` — ID of the created CI job
- `webhook_id` — ID of the created webhook
- `webhook_hmac_secret` — HMAC secret for the webhook
- `consumer_config` — Assembled JSON config for the proxy

### `modules/aws` (similar interface for `gcp`, `azure`)

**Inputs:**
| Variable | Type | Description |
|----------|------|-------------|
| `function_name` | `string` | Name for the Lambda function |
| `dbt_api_token` | `string` (sensitive) | dbt Cloud API token |
| `dbt_host` | `string` | dbt Cloud host |
| `github_token` | `string` (sensitive) | GitHub token |
| `webhook_hmac_secret` | `string` (sensitive) | HMAC secret from core module |
| `consumer_config` | `string` | JSON consumer config from core module |

**Creates:**
- Serverless function (Lambda / Cloud Function / Azure Function)
- API Gateway / HTTP endpoint
- Secret manager entries (read by name at runtime)
- IAM roles / permissions

**Outputs:**
- `proxy_url` — Public endpoint URL for the proxy

### Deploy Order (no circular dependency)

1. Cloud module deploys function + secrets (placeholder values)
2. Core module creates dbt Cloud resources with `proxy_url` → produces HMAC secret
3. Core module writes HMAC secret to cloud secret manager
4. Function reads secrets by name at runtime — always gets current values

## GitHub Composite Actions

### `trigger-dbt-ci`

**Trigger:** `merge_group`
**Inputs:** `dbt_token`, `dbt_account_id`, `dbt_job_id`, `dbt_host`
**Steps:**
1. Create a pending check run on `${{ github.event.merge_group.head_sha }}`
2. Trigger dbt Cloud CI job via `dbt-labs/dbt-cloud-job-action@v7` with:
   - `cause`: `{"merge_group_sha": "<head_sha>"}`
   - No wait for completion

### `update-check-run`

**Trigger:** `workflow_dispatch`
**Inputs:** `sha`, `status`, `job_name`, `details_url`, `summary`
**Steps:**
1. Update the check run on the given SHA to `success` or `failure`
2. Include job name and dbt Cloud run URL in the check run details

### `create-failure-issue`

**Trigger:** `workflow_dispatch`
**Inputs:** `run_id`, `job_name`, `project_name`, `dbt_host`, `dbt_account_id`, `error_details`, `ai_provider` (default: `claude`), `ai_api_key_secret` (default: `ANTHROPIC_API_KEY`)
**Steps:**
1. Fetch run details from dbt Cloud API
2. If AI analysis enabled:
   - Set up dbt Cloud MCP server
   - Call AI provider to analyze the failure
3. Create GitHub issue with:
   - Run metadata (job, project, environment, timestamps)
   - Error details
   - AI-generated analysis (if enabled)
   - Link to dbt Cloud run

## Design Decisions

1. **Proxy is stateless** — All context is derived from dbt Cloud API calls at event time. No database or state store needed.
2. **Config-driven routing** — Adding new consumers or changing routing only requires updating Terraform variables, not redeploying code.
3. **Secrets by name, not value** — Cloud function reads secrets at runtime, breaking the deploy-order dependency.
4. **Pluggable AI analysis** — Users can choose Claude, OpenAI, or disable AI in the failure issue action.
5. **`cause` field as context carrier** — The dbt Cloud job's `cause` field carries JSON context (merge group SHA) from the triggering action through to the proxy.
6. **Reusable composite actions** — Published from this repo for easy adoption; can move to templates later if needed.

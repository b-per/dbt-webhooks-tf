"""Analyze dbt Cloud job failures using pydantic-ai with dbt-mcp."""

import inspect
import os
import secrets
import sys

# Overridable via the action's `ai_model` input so the model is not baked into
# the script. Defaults preserve the previously hardcoded choices.
DEFAULT_MODELS = {
    "claude": "anthropic:claude-sonnet-4-6",
    "openai": "openai:gpt-4o",
}

API_KEY_ENV = {
    "claude": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
}

SYSTEM_PROMPT = (
    "You are a dbt Cloud failure analyst. "
    "You have access to the `get_job_run_error` tool. "
    "Call it with the provided run ID to get structured error details "
    "(compiled SQL, model unique IDs, truncated logs). "
    "Then provide a concise analysis with: "
    "1) Root cause, 2) Failed models/tests, 3) Suggested fix."
)


def _write_output(analysis: str) -> None:
    """Write the analysis to GITHUB_OUTPUT.

    The heredoc delimiter is randomised: a fixed `EOF` lets any model output
    containing a line `EOF` terminate the value early and inject further
    step outputs.
    """
    github_output = os.environ.get("GITHUB_OUTPUT")
    if not github_output:
        print(analysis)
        return
    delimiter = f"EOF_{secrets.token_hex(16)}"
    with open(github_output, "a", encoding="utf-8") as f:
        f.write(f"ANALYSIS<<{delimiter}\n{analysis}\n{delimiter}\n")


def _build_agent(model: str, server):
    """Construct the Agent across pydantic-ai MCP API revisions.

    Older releases take `mcp_servers=[...]` and require the caller to enter
    `agent.run_mcp_servers()` before running; newer ones take `toolsets=[...]`
    and manage the lifecycle themselves. Returns (agent, needs_context_manager).
    """
    from pydantic_ai import Agent

    params = inspect.signature(Agent.__init__).parameters
    if "toolsets" in params:
        return Agent(model, toolsets=[server], system_prompt=SYSTEM_PROMPT), False
    if "mcp_servers" in params:
        return Agent(model, mcp_servers=[server], system_prompt=SYSTEM_PROMPT), True
    raise RuntimeError(
        "Installed pydantic-ai exposes neither `toolsets` nor `mcp_servers` on "
        f"Agent.__init__ (parameters: {sorted(params)}). Pin pydantic-ai-slim to "
        "a known-good version in action.yml."
    )


def main():
    run_id = os.environ["RUN_ID"]
    job_name = os.environ["JOB_NAME"]
    error_message = os.environ.get("ERROR_MESSAGE", "Unknown error")
    ai_provider = os.environ["AI_PROVIDER"].lower()

    if ai_provider not in DEFAULT_MODELS:
        raise ValueError(
            f"Unsupported AI provider: {ai_provider} "
            f"(expected one of {sorted(DEFAULT_MODELS)})"
        )
    model = os.environ.get("AI_MODEL") or DEFAULT_MODELS[ai_provider]
    os.environ.setdefault(API_KEY_ENV[ai_provider], os.environ["AI_API_KEY"])

    # dbt-mcp needs the account ID to reach the Admin API; without it
    # get_job_run_error cannot resolve the run.
    mcp_env = {
        **os.environ,
        "DBT_HOST": os.environ["DBT_HOST"],
        "DBT_TOKEN": os.environ["DBT_TOKEN"],
        "DBT_ACCOUNT_ID": os.environ["DBT_ACCOUNT_ID"],
        "DBT_MCP_ENABLE_TOOLS": "get_job_run_error",
    }
    if os.environ.get("DBT_PROD_ENV_ID"):
        mcp_env["DBT_PROD_ENV_ID"] = os.environ["DBT_PROD_ENV_ID"]

    from pydantic_ai.mcp import MCPServerStdio

    server = MCPServerStdio("uvx", args=["dbt-mcp"], env=mcp_env)
    agent, needs_context_manager = _build_agent(model, server)

    user_prompt = (
        f"dbt Cloud job '{job_name}' (run ID: {run_id}) failed. "
        f"Initial error: {error_message}\n\n"
        f"Call `get_job_run_error` with run_id={run_id} to get full details, "
        f"then provide your analysis."
    )

    if needs_context_manager:
        with agent.run_mcp_servers():
            result = agent.run_sync(user_prompt)
    else:
        result = agent.run_sync(user_prompt)

    _write_output(result.output)


if __name__ == "__main__":
    try:
        main()
    except KeyError as e:
        print(f"::error::Missing required environment variable: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        # Issue creation still proceeds without an analysis, but the failure is
        # surfaced as a warning annotation with the actual cause rather than
        # being flattened into an indistinguishable "Analysis unavailable".
        print(f"::warning title=AI analysis failed::{type(e).__name__}: {e}", file=sys.stderr)
        _write_output(f"_AI analysis failed: {type(e).__name__}: {e}_")
        sys.exit(0)

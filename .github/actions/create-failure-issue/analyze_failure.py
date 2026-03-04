"""Analyze dbt Cloud job failures using pydantic-ai with dbt-mcp."""

import os
import sys


def main():
    # Required env vars
    run_id = os.environ["RUN_ID"]
    job_name = os.environ["JOB_NAME"]
    error_message = os.environ.get("ERROR_MESSAGE", "Unknown error")
    ai_provider = os.environ["AI_PROVIDER"].lower()

    # Map provider to pydantic-ai model string
    if ai_provider == "claude":
        model = "anthropic:claude-sonnet-4-6"
        os.environ.setdefault("ANTHROPIC_API_KEY", os.environ["AI_API_KEY"])
    elif ai_provider == "openai":
        model = "openai:gpt-4o"
        os.environ.setdefault("OPENAI_API_KEY", os.environ["AI_API_KEY"])
    else:
        raise ValueError(f"Unsupported AI provider: {ai_provider}")

    # Build dbt-mcp env
    mcp_env = {
        **os.environ,
        "DBT_HOST": os.environ["DBT_HOST"],
        "DBT_TOKEN": os.environ["DBT_TOKEN"],
        "DBT_MCP_ENABLE_TOOLS": "get_job_run_error",
    }
    if os.environ.get("DBT_PROD_ENV_ID"):
        mcp_env["DBT_PROD_ENV_ID"] = os.environ["DBT_PROD_ENV_ID"]

    from pydantic_ai import Agent
    from pydantic_ai.mcp import MCPServerStdio

    server = MCPServerStdio("uvx", args=["dbt-mcp"], env=mcp_env)

    agent = Agent(
        model,
        mcp_servers=[server],
        system_prompt=(
            "You are a dbt Cloud failure analyst. "
            "You have access to the `get_job_run_error` tool. "
            "Call it with the provided run ID to get structured error details "
            "(compiled SQL, model unique IDs, truncated logs). "
            "Then provide a concise analysis with: "
            "1) Root cause, 2) Failed models/tests, 3) Suggested fix."
        ),
    )

    user_prompt = (
        f"dbt Cloud job '{job_name}' (run ID: {run_id}) failed. "
        f"Initial error: {error_message}\n\n"
        f"Call `get_job_run_error` with run_id={run_id} to get full details, "
        f"then provide your analysis."
    )

    result = agent.run_sync(user_prompt)
    analysis = result.output

    # Write to GITHUB_OUTPUT
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a") as f:
            f.write(f"ANALYSIS<<EOF\n{analysis}\nEOF\n")
    else:
        print(analysis)


if __name__ == "__main__":
    try:
        main()
    except KeyError as e:
        print(f"::error::Missing required environment variable: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"::warning::AI analysis failed: {e}", file=sys.stderr)
        # Write empty analysis so issue creation proceeds
        github_output = os.environ.get("GITHUB_OUTPUT")
        if github_output:
            with open(github_output, "a") as f:
                f.write("ANALYSIS<<EOF\nAnalysis unavailable\nEOF\n")
        sys.exit(0)

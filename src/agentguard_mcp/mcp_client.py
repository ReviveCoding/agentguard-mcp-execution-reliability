from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from .mcp_process import spawn_isolated, wait_for_worker_result


async def _call_many(
    domain: str,
    db_path: str | Path,
    calls: list[tuple[str, dict[str, Any]]],
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Run calls in one actual stdio MCP session and capture published input contracts."""

    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "agentguard_mcp.mcp_servers.runtime",
            "--domain",
            domain,
            "--db",
            str(db_path),
        ],
    )
    responses: list[dict[str, Any]] = []
    schemas: dict[str, list[str]] = {}
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {tool.name for tool in tools.tools}
            schemas = {
                str(tool.name): sorted(
                    str(name) for name in getattr(tool, "inputSchema", {}).get("properties", {})
                )
                for tool in tools.tools
            }
            for tool_name, arguments in calls:
                if tool_name not in names:
                    raise RuntimeError(f"expected tool {tool_name}, available={sorted(names)}")
                result = await session.call_tool(tool_name, arguments)
                structured = getattr(result, "structuredContent", None)
                if structured is not None:
                    responses.append(dict(structured))
                    continue
                content = getattr(result, "content", [])
                text = getattr(content[0], "text", "") if content else ""
                try:
                    responses.append(json.loads(text))
                except json.JSONDecodeError:
                    responses.append({"text": text} if text else {"status": "empty_result"})
    return responses, schemas


def call_tool(
    domain: str, db_path: str | Path, tool_name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Call one local MCP tool through an actual stdio client/server session."""

    return asyncio.run(_call_many(domain, db_path, [(tool_name, arguments)]))[0][0]


def validate_local_mcp(db_path: str | Path, *, timeout_seconds: int = 90) -> dict[str, Any]:
    """Validate local stdio MCP servers through isolated domain workers.

    The caller uses a result file rather than a captured subprocess pipe. This prevents a completed
    validation from hanging a later validation when an MCP transport descendant outlives a direct
    worker while retaining an inherited file descriptor.
    """

    target = Path(db_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    result_path = target.parent / f".{target.stem}.mcp-validation-{uuid.uuid4().hex}.json"
    process = spawn_isolated(
        [
            sys.executable,
            "-m",
            "agentguard_mcp.mcp_validation_worker",
            "--db",
            str(target),
            "--result",
            str(result_path),
        ]
    )
    try:
        result = wait_for_worker_result(process, result_path, timeout_seconds=timeout_seconds)
    finally:
        result_path.unlink(missing_ok=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate AgentGuard local stdio MCP servers")
    parser.add_argument("--db", required=True)
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args()
    result = validate_local_mcp(args.db, timeout_seconds=args.timeout)
    print(json.dumps(result, sort_keys=True))
    if result.get("ok") is not True:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

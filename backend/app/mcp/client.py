"""
MCP Client — connects to the stdio MCP server and calls get_patient / get_rule.
"""
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession
from backend.app.agents.wyres_telemetry import emit_wyres_trace

# Absolute path to mcp_server/server.py
_SERVER_SCRIPT = str(Path(__file__).resolve().parent.parent.parent.parent / "mcp_server" / "server.py")
_PYTHON = sys.executable


async def _call_tool(tool_name: str, arguments: dict) -> dict:
    """Spin up the MCP stdio server, call one tool, return its result."""
    server_params = StdioServerParameters(
        command=_PYTHON,
        args=[_SERVER_SCRIPT],
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            # result.content is a list of ToolResultContent
            if result.content:
                raw = result.content[0]
                if hasattr(raw, "text"):
                    try:
                        return json.loads(raw.text)
                    except json.JSONDecodeError:
                        return {"raw": raw.text}
            return {}


def get_patient(patient_id: str) -> dict:
    start_ts = time.time()
    try:
        res = asyncio.run(_call_tool("get_patient", {"patient_id": patient_id}))
        emit_wyres_trace(
            name="mriiq:mcp.tool.get_patient",
            run_type="tool",
            provider="mriiq-mcp",
            model="mcp-prior-auth-server",
            feature="mcp-tool-runtime",
            category="tool",
            openinference_kind="TOOL",
            start_time=start_ts,
            end_time=time.time(),
            input_data={"toolName": "get_patient", "patient_id": patient_id},
            output_data={"found": "error" not in res, "plan_active": res.get("plan_active")},
            tags=["mcp", "tool", "prior_auth"],
            metadata={"toolName": "get_patient"},
        )
        return res
    except Exception as exc:
        emit_wyres_trace(
            name="mriiq:mcp.tool.get_patient",
            run_type="tool",
            provider="mriiq-mcp",
            model="mcp-prior-auth-server",
            feature="mcp-tool-runtime",
            category="tool",
            openinference_kind="TOOL",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"toolName": "get_patient", "patient_id": patient_id},
            tags=["mcp", "tool", "error"],
            metadata={"toolName": "get_patient"},
        )
        raise


def get_rule() -> dict:
    start_ts = time.time()
    try:
        res = asyncio.run(_call_tool("get_rule", {}))
        emit_wyres_trace(
            name="mriiq:mcp.tool.get_rule",
            run_type="tool",
            provider="mriiq-mcp",
            model="mcp-prior-auth-server",
            feature="mcp-tool-runtime",
            category="tool",
            openinference_kind="TOOL",
            start_time=start_ts,
            end_time=time.time(),
            input_data={"toolName": "get_rule"},
            output_data={
                "min_pain_weeks": res.get("min_pain_weeks"),
                "min_physio_weeks": res.get("min_physio_weeks"),
            },
            tags=["mcp", "tool", "prior_auth"],
            metadata={"toolName": "get_rule"},
        )
        return res
    except Exception as exc:
        emit_wyres_trace(
            name="mriiq:mcp.tool.get_rule",
            run_type="tool",
            provider="mriiq-mcp",
            model="mcp-prior-auth-server",
            feature="mcp-tool-runtime",
            category="tool",
            openinference_kind="TOOL",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"toolName": "get_rule"},
            tags=["mcp", "tool", "error"],
            metadata={"toolName": "get_rule"},
        )
        raise

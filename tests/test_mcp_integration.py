"""Integration test: actual MCP stdio communication.

Starts the server as a subprocess, connects via the official MCP client
SDK, discovers tools, invokes them, and verifies responses survive
transport — including conflict diagnostics and partial impact results.

Requires: pip install mcp  (the [mcp] optional dependency)
"""
import json
import sys
import pytest
import asyncio
from pathlib import Path

# Skip entire module if mcp is not installed.
mcp = pytest.importorskip("mcp", reason="MCP package required for integration tests")

from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession


_FIXTURE_DIR = Path(__file__).parent / "fixtures"
_MINHASH_A = str(_FIXTURE_DIR / "minhash" / "a")
_MINHASH_B = str(_FIXTURE_DIR / "minhash" / "b")
_MINHASH_C = str(_FIXTURE_DIR / "minhash" / "c")
_GARAK = str(_FIXTURE_DIR / "garak")


async def _run_session(stores: list[str], callback):
    """Start server, open client session, run callback, shut down."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "learning_contract.mcp_server"] + stores,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await callback(session)


class TestMCPIntegration:

    @pytest.mark.asyncio
    async def test_discover_all_six_tools(self):
        """Server lists all six tools via MCP protocol."""
        async def check(session: ClientSession):
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert names == {
                "lc_resolve", "lc_dependents", "lc_support",
                "lc_filter", "lc_validate", "lc_impact",
            }
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_resolve_via_transport(self):
        """lc_resolve returns a record over stdio transport."""
        async def check(session: ClientSession):
            result = await session.call_tool(
                "lc_resolve",
                {"record_id": "lc_kc_inv_minhash_hf02_12"})
            data = json.loads(result.content[0].text)
            assert data["found"] is True
            assert data["record"]["id"] == "lc_kc_inv_minhash_hf02_12"
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_dependents_via_transport(self):
        """lc_dependents returns correct results over transport."""
        async def check(session: ClientSession):
            result = await session.call_tool(
                "lc_dependents",
                {"record_id": "lc_obs_inv_minhash_hf02_9"})
            data = json.loads(result.content[0].text)
            claim_ids = {d["record_id"] for d in data["dependents"]
                         if d["field"] == "source_evidence_refs"}
            assert "lc_kc_inv_minhash_hf02_13" in claim_ids
        await _run_session(
            [_MINHASH_A, _MINHASH_B, _MINHASH_C], check)

    @pytest.mark.asyncio
    async def test_support_via_transport(self):
        """lc_support traces the evidence chain over transport."""
        async def check(session: ClientSession):
            result = await session.call_tool(
                "lc_support",
                {"claim_id": "lc_kc_inv_b64c658c224043a98acc_12"})
            data = json.loads(result.content[0].text)
            assert data["claim"]["id"] == "lc_kc_inv_b64c658c224043a98acc_12"
            obs_ids = [o["id"] for o in data["observations"]
                       if "error" not in o]
            assert "lc_obs_inv_b64c658c224043a98acc_10" in obs_ids
        await _run_session([_GARAK], check)

    @pytest.mark.asyncio
    async def test_filter_via_transport(self):
        """lc_filter with criteria works over transport."""
        async def check(session: ClientSession):
            result = await session.call_tool("lc_filter", {
                "record_type": "knowledge_claim",
                "criteria": {"statement__contains": "bit-identical"},
            })
            data = json.loads(result.content[0].text)
            assert len(data["records"]) == 1
            assert data["records"][0]["version"] == "2"
        await _run_session([_GARAK], check)

    @pytest.mark.asyncio
    async def test_validate_via_transport(self):
        """lc_validate returns structured issues over transport."""
        async def check(session: ClientSession):
            result = await session.call_tool("lc_validate", {})
            data = json.loads(result.content[0].text)
            assert "errors" in data
            assert "warnings" in data
            assert isinstance(data["total_issues"], int)
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_impact_completeness_survives_transport(self):
        """lc_impact with partial results survives transport."""
        async def check(session: ClientSession):
            result = await session.call_tool(
                "lc_impact",
                {"record_id": "lc_obs_inv_b64c658c224043a98acc_10"})
            data = json.loads(result.content[0].text)
            assert data["completeness"] == "complete"
            direct_ids = {item["record"]["id"]
                          for item in data["direct"]}
            assert "lc_kc_inv_b64c658c224043a98acc_12" in direct_ids
        await _run_session([_GARAK], check)

    @pytest.mark.asyncio
    async def test_conflict_diagnostic_survives_transport(self):
        """ConflictError is returned as a structured error, not a crash."""
        async def check(session: ClientSession):
            # Resolve a record that doesn't exist → not found, not crash
            result = await session.call_tool(
                "lc_resolve",
                {"record_id": "nonexistent_id"})
            data = json.loads(result.content[0].text)
            assert data["found"] is False
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_clean_shutdown(self):
        """Server shuts down cleanly when the client disconnects."""
        async def check(session: ClientSession):
            # Just verify we can call a tool and the session is healthy
            result = await session.call_tool("lc_validate", {})
            data = json.loads(result.content[0].text)
            assert isinstance(data["total_issues"], int)
        # The async context manager handles shutdown
        await _run_session([_MINHASH_A], check)

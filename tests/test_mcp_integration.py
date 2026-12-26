"""Integration test: actual MCP stdio communication.

Starts the server as a subprocess, connects via the official MCP client
SDK, discovers tools, invokes them, and verifies responses survive
transport — including conflict diagnostics and partial impact results.

Requires: pip install learning-contract[mcp] pytest-asyncio
"""
import json
import os
import sys
import pytest
import asyncio
from pathlib import Path
from tempfile import mkdtemp

mcp = pytest.importorskip("mcp", reason="MCP package required")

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


def _write_records(store_dir: Path, rtype: str, records: list[dict]):
    path = store_dir / f"{rtype}s.jsonl"
    with path.open("a") as f:
        for rec in records:
            rec.setdefault("record_type", rtype)
            f.write(json.dumps(rec, sort_keys=True) + "\n")


class TestMCPIntegration:

    @pytest.mark.asyncio
    async def test_discover_all_six_tools(self):
        async def check(session):
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            # Core 6 tools always present
            assert {
                "lc_resolve", "lc_dependents", "lc_support",
                "lc_filter", "lc_validate", "lc_impact",
            }.issubset(names)
            # Consultation tools present when enabled (default)
            assert "lc_consult" in names
            assert "lc_what_do_we_know" in names
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_resolve_via_transport(self):
        async def check(session):
            result = await session.call_tool(
                "lc_resolve",
                {"record_id": "lc_kc_inv_minhash_hf02_12"})
            data = json.loads(result.content[0].text)
            assert data["found"] is True
            assert data["record"]["id"] == "lc_kc_inv_minhash_hf02_12"
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_dependents_via_transport(self):
        async def check(session):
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
        async def check(session):
            result = await session.call_tool(
                "lc_support",
                {"claim_id": "lc_kc_inv_b64c658c224043a98acc_12"})
            data = json.loads(result.content[0].text)
            assert data["claim"]["id"] == "lc_kc_inv_b64c658c224043a98acc_12"
        await _run_session([_GARAK], check)

    @pytest.mark.asyncio
    async def test_filter_via_transport(self):
        async def check(session):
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
        async def check(session):
            result = await session.call_tool("lc_validate", {})
            data = json.loads(result.content[0].text)
            assert "errors" in data
            assert isinstance(data["total_issues"], int)
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_conflict_error_over_transport(self, tmp_path):
        """Actual conflicting record produces an error over transport."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_conflict", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])

        async def check(session):
            result = await session.call_tool(
                "lc_resolve", {"record_id": "kc_conflict"})
            # FastMCP wraps the error message; isError is set at protocol level
            assert result.isError is True
            assert "conflict" in result.content[0].text.lower()
        await _run_session([str(a), str(b)], check)

    @pytest.mark.asyncio
    async def test_partial_impact_over_transport(self, tmp_path):
        """Actual partial impact result (missing decision) survives transport."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_1", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "knowledge_claim", [{
            "id": "kc_1", "version": "1", "statement": "claim",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_1"],
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        _write_records(d, "knowledge_application", [{
            "id": "ka_1",
            "knowledge_claim_id": "kc_1",
            "knowledge_claim_version": "1",
            "target_decision_id": "dp_missing",
            "applicability_assessment": "applicable",
            "applicability_rationale": "matches",
            "action_influenced": "adopted",
            "revalidation_required": "no",
        }])

        async def check(session):
            result = await session.call_tool(
                "lc_impact", {"record_id": "obs_1"})
            data = json.loads(result.content[0].text)
            assert data["completeness"] == "partial"
            excluded_ids = {e["id"] for e in data["excluded"]}
            assert "dp_missing" in excluded_ids
        await _run_session([str(d)], check)

    @pytest.mark.asyncio
    async def test_clean_shutdown(self):
        async def check(session):
            result = await session.call_tool("lc_validate", {})
            data = json.loads(result.content[0].text)
            assert isinstance(data["total_issues"], int)
        await _run_session([_MINHASH_A], check)

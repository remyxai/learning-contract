"""MCP integration tests for consultation tools.

Tests actual stdio transport for lc_consult and lc_what_do_we_know,
including empty results, backend disclosure, and consultation-disabled mode.

Requires: pip install learning-contract[mcp] pytest-asyncio
"""
import json
import sys
import pytest
from pathlib import Path

mcp = pytest.importorskip("mcp", reason="MCP package required")

from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession


_FIXTURE_DIR = Path(__file__).parent / "fixtures"
_MINHASH_A = str(_FIXTURE_DIR / "minhash" / "a")


async def _run_session(stores: list[str], callback,
                       extra_args: list[str] | None = None):
    """Start server, open client session, run callback."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "learning_contract.mcp_server"]
             + (extra_args or []) + stores,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await callback(session)


class TestConsultationMCPIntegration:

    @pytest.mark.asyncio
    async def test_consultation_tools_discovered(self):
        """lc_consult and lc_what_do_we_know appear in tool list."""
        async def check(session):
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert "lc_consult" in names
            assert "lc_what_do_we_know" in names
            # Core tools still present
            assert "lc_resolve" in names
            assert "lc_filter" in names
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consultation_disabled_mode(self):
        """--no-consultation serves exactly the 6 core tools."""
        async def check(session):
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert names == {
                "lc_resolve", "lc_dependents", "lc_support",
                "lc_filter", "lc_validate", "lc_impact",
            }
            assert "lc_consult" not in names
            assert "lc_what_do_we_know" not in names
        await _run_session([_MINHASH_A], check,
                           extra_args=["--no-consultation"])

    @pytest.mark.asyncio
    async def test_keyword_backend_disclosed(self):
        """No --embedding-model flag means keyword retrieval, disclosed."""
        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "What is the recall at the configured threshold?"})
            data = json.loads(result.content[0].text)
            assert data["status"] == "candidates_found"
            assert data["backend"] == "keyword"
            for candidate in data["candidates"]:
                assert candidate["backend"] == "keyword"
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consult_returns_valid_json(self):
        """lc_consult returns parseable JSON with the expected structure."""
        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "What is the recall at the configured threshold?"})
            data = json.loads(result.content[0].text)
            # The MinHash fixture documents recall-at-threshold, so this
            # query SHOULD retrieve candidates under the default backend
            assert data["status"] == "candidates_found"
            assert data["count"] >= 1
            assert "backend" in data
            assert data["backend"] in ("embedding", "keyword")
            assert "caveat" in data
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consult_candidates_have_required_fields(self):
        """Each candidate has claim, score, limitations, backend."""
        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "MinHash LSH recall at threshold",
                 "top_k": 3})
            data = json.loads(result.content[0].text)
            if data["status"] == "candidates_found":
                for candidate in data["candidates"]:
                    assert "claim" in candidate
                    assert "id" in candidate["claim"]
                    assert "statement" in candidate["claim"]
                    assert "score" in candidate
                    assert "backend" in candidate
                    assert "limitations" in candidate
                    assert "scope" in candidate["limitations"]
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consult_empty_result_has_required_fields(self):
        """Empty results still disclose store size, backend, and guidance."""
        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "quantum entanglement in superconducting circuits",
                 "top_k": 3})
            data = json.loads(result.content[0].text)
            assert data["status"] == "no_relevant_knowledge"
            assert "claims_indexed" in data
            assert data["claims_indexed"] > 0
            assert "backend" in data
            assert data["backend"] in ("embedding", "keyword")
            assert "query" in data
            assert "message" in data
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consult_unrelated_query_empty(self):
        """Unrelated queries return no_relevant_knowledge."""
        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "quantum entanglement in superconducting circuits",
                 "top_k": 3})
            data = json.loads(result.content[0].text)
            assert data["status"] == "no_relevant_knowledge"
            assert "claims_indexed" in data
            assert data["claims_indexed"] > 0  # Store has claims, just none relevant
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_what_do_we_know_returns_broader(self):
        """lc_what_do_we_know returns at a lower threshold."""
        async def check(session):
            result = await session.call_tool(
                "lc_what_do_we_know",
                {"topic": "deduplication"})
            data = json.loads(result.content[0].text)
            assert data["status"] in ("related_knowledge_found",
                                       "no_related_knowledge")
            if data["status"] == "related_knowledge_found":
                assert "caveat" in data
                assert "broad" in data["caveat"].lower() or "orientation" in data["caveat"].lower()
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consult_scores_do_not_imply_applicability(self):
        """Response includes caveat about scores vs applicability."""
        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "threshold recall"})
            data = json.loads(result.content[0].text)
            if data["status"] == "candidates_found":
                assert "caveat" in data
                caveat = data["caveat"].lower()
                assert "applicability" in caveat or "verify" in caveat
        await _run_session([_MINHASH_A], check)

    @pytest.mark.asyncio
    async def test_consult_empty_store(self):
        """Consultation on a store with no knowledge_claims returns empty."""
        import tempfile, os
        tmp = tempfile.mkdtemp()
        # Create a minimal valid store with no claims
        with open(os.path.join(tmp, "observations.jsonl"), "w") as f:
            f.write(json.dumps({"record_type": "observation", "id": "obs_1",
                                "statement": "test", "provenance": "test"}) + "\n")

        async def check(session):
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "anything"})
            data = json.loads(result.content[0].text)
            assert data["status"] == "no_relevant_knowledge"
            assert data["claims_indexed"] == 0
        await _run_session([tmp], check)

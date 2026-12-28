#!/usr/bin/env python3
"""E2E demonstration stage 6 — independent access via real MCP transport.

A DETERMINISTIC client (no model inference) boots the Learning Contract MCP
server as a fresh subprocess and retrieves knowledge over the actual MCP
stdio protocol. This demonstrates INTEROPERABILITY: an independent consumer
that has never seen the campaign can discover and retrieve the records.

It does NOT demonstrate autonomous agent judgment — that distinction is
explicit per the acceptance review; the application stage (stage 7) is
documented separately as retrieval feeding a recorded decision.

Stages exercised here (of the 8-stage acceptance plan):
  6. Independent access  — tools/list + lc_consult + lc_what_do_we_know
  (stage 4 external evidence and stage 8 maintenance run in run_e2e_demo.py)
"""
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

STORE = str(__import__("pathlib").Path(__file__).parent / "store")


async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "learning_contract.mcp_server", STORE],
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # tool discovery — a fresh consumer learns the interface itself
            tools = await session.list_tools()
            names = sorted(t.name for t in tools.tools)
            print(f"TOOLS DISCOVERED ({len(names)}): {names}")
            assert any("consult" in n for n in names), "consultation tools must be exposed"

            # retrieval — the pwling_v2 upstream-readiness uncertainty
            result = await session.call_tool(
                "lc_consult",
                {"uncertainty": "mechanism pinned brief fidelity reference implementation"},
            )
            payload = json.loads(result.content[0].text)
            hits = [r["claim"]["id"] for r in payload.get("candidates", [])]
            print(f"LC_CONSULT: backend={payload.get('backend')} claims_indexed={payload.get('claims_indexed')}")
            print(f"  top hits: {hits[:4]}")
            # accessibility against EXPECTED claim ids, not arbitrary nonempty retrieval
            assert payload.get("claims_indexed") == 6, payload.get("claims_indexed")
            for expected in ("kc_brief_pinned_math_carries_fidelity_without_reference_access",
                             "kc_numeric_equivalence_audit_method"):
                assert expected in hits, f"expected claim {expected} not retrieved"

            # second tool — store overview (topic-scoped; the fresh consumer
            # learns the argument surface from tools/list, as intended)
            result2 = await session.call_tool(
                "lc_what_do_we_know", {"topic": "fidelity"})
            overview = json.loads(result2.content[0].text)
            print(f"LC_WHAT_DO_WE_KNOW(fidelity): status={overview.get('status')} "
                  f"count={overview.get('count')}")
            assert overview.get("count") == 3, overview.get("count")

            # a second uncertainty: the correction-and-impact story
            result3 = await session.call_tool(
                "lc_consult",
                {"uncertainty": "never-worse guarantee scope hurt conditions"},
            )
            payload3 = json.loads(result3.content[0].text)
            hits3 = [r["claim"]["id"] for r in payload3.get("candidates", [])]
            print(f"LC_CONSULT #2: {hits3[:3]}")
            for expected in ("kc_rankkv_reranking_safe_inert",
                             "kc_rankkv_never_worse_guarantee"):
                assert expected in hits3, f"expected claim {expected} not retrieved"

            print("\nINDEPENDENT ACCESS VERIFIED: deterministic MCP client "
                  "discovered the interface and retrieved campaign findings "
                  "with zero prior context (interoperability milestone).")


if __name__ == "__main__":
    asyncio.run(main())

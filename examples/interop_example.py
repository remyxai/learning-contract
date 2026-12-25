#!/usr/bin/env python3
"""Interoperability example: consume a Learning Contract store without Investigate.

This script demonstrates how an independent tool can:
1. Load LC stores using StoreAccessor
2. Query claims by structured criteria
3. Trace evidence chains
4. Assess impact when evidence changes
5. Run structural validation

No Investigate CLI, no MCP server, no model calls required.
"""
from pathlib import Path
from learning_contract import StoreAccessor


def main():
    import sys
    if len(sys.argv) < 2:
        print("Usage: python interop_example.py /path/to/store [...]")
        print("\nTry with the campaign fixtures:")
        print("  python interop_example.py tests/fixtures/minhash/a "
              "tests/fixtures/minhash/b tests/fixtures/minhash/c")
        sys.exit(1)

    dirs = [Path(d) for d in sys.argv[1:]]
    acc = StoreAccessor(*dirs)

    # 1. Validate structural integrity
    print("=" * 60)
    print("1. STRUCTURAL VALIDATION")
    print("=" * 60)
    issues = acc.validate()
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    print(f"   {len(errors)} errors, {len(warnings)} warnings")
    for e in errors[:5]:
        print(f"   ERROR: {e['record_id']}: {e['issue']}")

    # 2. Discover claims
    print(f"\n{'=' * 60}")
    print("2. DISCOVER CLAIMS")
    print("=" * 60)
    claims = acc.filter("knowledge_claim")
    print(f"   {len(claims)} active claims (superseded excluded)")
    for c in claims[:5]:
        stmt = c["statement"][:80]
        print(f"   {c['id']}: {stmt}...")

    # 3. Trace evidence chain for first claim
    if claims:
        print(f"\n{'=' * 60}")
        print(f"3. EVIDENCE CHAIN: {claims[0]['id']}")
        print("=" * 60)
        chain = acc.support(claims[0]["id"])
        print(f"   Observations: {len(chain['observations'])}")
        print(f"   Interventions: {len(chain['interventions'])}")
        print(f"   Evidence: {len(chain['evidence'])}")
        print(f"   Validity records: {len(chain['evidence_validity'])}")
        for obs in chain["observations"]:
            if "error" not in obs:
                print(f"   → {obs['id']}: {obs['measured_property']} "
                      f"= {obs['value']}")

    # 4. Impact analysis
    # Find an observation to impact
    all_obs = acc.filter("observation")
    if all_obs:
        obs_id = all_obs[0]["id"]
        print(f"\n{'=' * 60}")
        print(f"4. IMPACT ANALYSIS: {obs_id}")
        print("=" * 60)
        impact = acc.impact(obs_id)
        print(f"   Direct dependents: {len(impact['direct'])}")
        print(f"   Transitive dependents: {len(impact['transitive'])}")
        print(f"   Affected decisions: {len(impact['affected_decisions'])}")
        print(f"   Completeness: {impact['completeness']}")
        for item in impact["direct"]:
            rec = item["record"]
            print(f"   → {rec['id']} ({rec['record_type']}) "
                  f"via {item['via_field']}")
        for cid, rs in impact["remaining_support"].items():
            outside = len(rs["outside_affected"])
            within = len(rs["within_affected"])
            print(f"   {cid}: {outside} refs outside affected set, "
                  f"{within} also affected")

    # 5. Resolve a specific record
    if claims:
        print(f"\n{'=' * 60}")
        print(f"5. RESOLVE: {claims[0]['id']}")
        print("=" * 60)
        rec = acc.resolve(claims[0]["id"])
        if rec:
            print(f"   Type: {rec['record_type']}")
            print(f"   Statement: {rec['statement'][:100]}")
            print(f"   Scope: {rec.get('established_scope', 'N/A')}")
            print(f"   Applicability: {rec.get('applicability_conditions', 'N/A')}")
            print(f"   Exclusions: {rec.get('exclusion_conditions', 'N/A')}")

    print(f"\n{'=' * 60}")
    print("Done. No Investigate CLI or MCP server was needed.")
    print("=" * 60)


if __name__ == "__main__":
    main()

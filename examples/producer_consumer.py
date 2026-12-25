#!/usr/bin/env python3
"""Independent producer → MCP consumer: round-trip interoperability.

Demonstrates the full cycle WITHOUT Investigate:
1. A benchmark script captures a measurement using Learning Contract's
   native API (Contract.add).
2. The resulting store is consumed via StoreAccessor operations.

This establishes that Learning Contract is an interoperable specification,
not merely Investigate's internal storage format.
"""
import json
import hashlib
import time
from pathlib import Path
from tempfile import mkdtemp

from learning_contract import Contract, StoreAccessor


def produce_measurement():
    """Simulate an independent benchmark that captures its results
    as Learning Contract records."""
    store_dir = Path(mkdtemp(prefix="lc_benchmark_"))
    store = Contract(store_dir, create=True)

    # 1. Register the benchmark script as evidence.
    store.add("evidence",
              id="ev_bench_design_1",
              investigation_id="inv_bench_001",
              kind="design_document",
              ref=f"sha256:{hashlib.sha256(b'sort benchmark v1').hexdigest()[:16]}",
              description="Sort benchmark: compare timsort vs quicksort on random arrays",
              produced_by="benchmark_script",
              registered_by="producer_example",
              registered_at="2026-12-25T12:00:00Z",
              event="committed")

    # 2. Record the intervention (running the benchmark).
    store.add("intervention",
              id="iv_bench_exec_1",
              investigation_id="inv_bench_001",
              name="direct_execution: python3 sort_benchmark.py",
              intended_purpose="measure sort performance",
              fidelity=1,
              execution_status="executed",
              execution_provenance="directly_observed",
              governing_design="ev_bench_design_1",
              actual_result={"returncode": 0},
              actual_cost={"wall_seconds": 2.3},
              created_at="2026-12-25T12:01:00Z",
              outcome_available_at="2026-12-25T12:01:02Z")

    # 3. Record the actual measurement.
    store.add("observation",
              id="obs_bench_1",
              investigation_id="inv_bench_001",
              intervention_id="iv_bench_exec_1",
              measured_property="timsort_vs_quicksort_speedup",
              value="1.23",
              conditions="n=100000, random uniform, Python 3.10, 10 trials",
              instrument="time.perf_counter_ns, median of 10",
              provenance="directly_observed",
              established_scope="single machine, single n, uniform distribution",
              created_at="2026-12-25T12:01:02Z")

    # 4. Record the finding as a knowledge claim.
    store.add("knowledge_claim",
              id="kc_bench_1",
              version="1",
              statement="Timsort is 1.23x faster than quicksort on random uniform arrays at n=100000",
              knowledge_type="scoped_finding",
              category="empirical",
              source_evidence_refs=["obs_bench_1"],
              derivation_method="investigation",
              applicability_conditions="random uniform arrays, n=100000, Python 3.10",
              exclusion_conditions="sorted/partially-sorted inputs; other array sizes; other languages",
              adjudication_status="unadjudicated",
              established_scope="single machine, single n, uniform distribution",
              claim_scope="timsort vs quicksort on random uniform data at this scale")

    # 5. Record evidence validity conditions.
    store.add("evidence_validity",
              id="evv_bench_1",
              evidence_ref="obs_bench_1",
              applicable_versions="Python 3.10",
              applicable_environments="Linux x86_64",
              conditions="n=100000, random uniform, 10 trials",
              known_since="2026-12-25T12:01:02Z",
              invalidation_reason="on different hardware, Python version, array size, or distribution")

    # Validate the store.
    problems = store.validate()
    assert not problems, f"Store validation failed: {problems}"

    return store_dir


def consume_via_accessor(store_dir: Path):
    """Consume the independently produced store using StoreAccessor."""
    acc = StoreAccessor(store_dir)

    print("=" * 60)
    print("INDEPENDENT PRODUCER → ACCESSOR CONSUMER")
    print("=" * 60)

    # Validate structural integrity.
    issues = acc.validate()
    errors = [i for i in issues if i["severity"] == "error"]
    print(f"\n1. Validation: {len(errors)} errors")
    assert len(errors) == 0

    # Discover claims.
    claims = acc.filter("knowledge_claim")
    print(f"2. Claims discovered: {len(claims)}")
    for c in claims:
        print(f"   {c['id']}: {c['statement'][:70]}...")
        print(f"   Scope: {c.get('established_scope', 'N/A')}")
        print(f"   Exclusions: {c.get('exclusion_conditions', 'N/A')}")

    # Trace evidence chain.
    chain = acc.support(claims[0]["id"])
    print(f"\n3. Evidence chain for {claims[0]['id']}:")
    print(f"   Observations: {len(chain['observations'])}")
    for obs in chain["observations"]:
        if "error" not in obs:
            print(f"   → {obs['measured_property']} = {obs['value']}")
            print(f"     Conditions: {obs['conditions']}")
    print(f"   Interventions: {len(chain['interventions'])}")
    print(f"   Evidence: {len(chain['evidence'])}")
    print(f"   Validity records: {len(chain['evidence_validity'])}")
    for evv in chain["evidence_validity"]:
        print(f"   Invalidation: {evv.get('invalidation_reason', 'N/A')}")

    # Impact analysis.
    impact = acc.impact("obs_bench_1")
    print(f"\n4. Impact of obs_bench_1:")
    print(f"   Direct dependents: {len(impact['direct'])}")
    print(f"   Completeness: {impact['completeness']}")
    for cid, rs in impact["remaining_support"].items():
        print(f"   {cid}: {len(rs['outside_affected'])} refs outside affected set")

    # Resolve with version.
    rec = acc.resolve("kc_bench_1", version="1")
    print(f"\n5. Resolve kc_bench_1 v1: {'found' if rec else 'not found'}")
    rec2 = acc.resolve("kc_bench_1", version="2")
    print(f"   Resolve kc_bench_1 v2: {'found' if rec2 else 'not found (correct)'}")

    print(f"\n{'=' * 60}")
    print("Round-trip complete. No Investigate CLI was used.")
    print("Producer used Contract.add(). Consumer used StoreAccessor.")
    print("=" * 60)

    return True


def main():
    print("Creating store from independent benchmark...\n")
    store_dir = produce_measurement()
    print(f"Store created at: {store_dir}\n")
    success = consume_via_accessor(store_dir)
    return 0 if success else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())

#!/usr/bin/env python3
"""Independent producer → consumer: round-trip interoperability.

Demonstrates the full cycle WITHOUT Investigate:
1. Commit an experimental design.
2. Run an actual deterministic measurement (comparison counting in sorts).
3. Capture the result using Learning Contract's native API.
4. Consume the store via StoreAccessor.

This establishes that Learning Contract is an interoperable specification,
not merely Investigate's internal storage format.
"""
import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import mkdtemp

from learning_contract import Contract, StoreAccessor


# ---------------------------------------------------------------
# The actual measurement: count comparisons in two sort algorithms
# ---------------------------------------------------------------

_comparison_count = 0


def _counting_lt(a, b):
    global _comparison_count
    _comparison_count += 1
    return a < b


def insertion_sort(arr):
    result = list(arr)
    for i in range(1, len(result)):
        key = result[i]
        j = i - 1
        while j >= 0 and _counting_lt(key, result[j]):
            result[j + 1] = result[j]
            j -= 1
        result[j + 1] = key
    return result


def merge_sort(arr):
    if len(arr) <= 1:
        return list(arr)
    mid = len(arr) // 2
    left = merge_sort(arr[:mid])
    right = merge_sort(arr[mid:])
    merged = []
    i = j = 0
    while i < len(left) and j < len(right):
        if _counting_lt(left[i], right[j]):
            merged.append(left[i])
            i += 1
        else:
            merged.append(right[j])
            j += 1
    merged.extend(left[i:])
    merged.extend(right[j:])
    return merged


def run_benchmark(n: int, seed: int) -> dict:
    global _comparison_count
    import random
    rng = random.Random(seed)
    data = [rng.randint(0, 10000) for _ in range(n)]

    _comparison_count = 0
    insertion_result = insertion_sort(data)
    insertion_comparisons = _comparison_count

    _comparison_count = 0
    merge_result = merge_sort(data)
    merge_comparisons = _comparison_count

    assert insertion_result == sorted(data)
    assert merge_result == sorted(data)

    return {
        "n": n, "seed": seed,
        "insertion_sort_comparisons": insertion_comparisons,
        "merge_sort_comparisons": merge_comparisons,
        "ratio": round(insertion_comparisons / merge_comparisons, 2),
    }


# ---------------------------------------------------------------
# Produce: commit design, execute, capture as LC records
# ---------------------------------------------------------------

def produce_measurement():
    n, seed = 500, 42
    store_dir = Path(mkdtemp(prefix="lc_benchmark_"))
    store = Contract(store_dir, create=True)

    # 1. Commit the design BEFORE execution.
    design_time = datetime.now(timezone.utc).isoformat()
    design_hash = hashlib.sha256(
        f"comparison-count benchmark v1 n={n} seed={seed}".encode()
    ).hexdigest()[:16]
    store.add("evidence",
              id="ev_design_1",
              investigation_id="inv_sort_001",
              kind="design_document",
              ref=f"sha256:{design_hash}",
              description="Comparison-count benchmark: insertion vs merge sort",
              produced_by="producer_consumer.py",
              registered_by="producer_example",
              registered_at=design_time,
              event="committed")

    # 2. Execute the benchmark.
    start = time.perf_counter()
    results = run_benchmark(n, seed)
    elapsed = time.perf_counter() - start
    exec_time = datetime.now(timezone.utc).isoformat()

    print(f"Benchmark: insertion={results['insertion_sort_comparisons']} "
          f"merge={results['merge_sort_comparisons']} "
          f"ratio={results['ratio']}x (n={n}, {elapsed:.4f}s)")

    # 3. Record the intervention with actual timestamps.
    store.add("intervention",
              id="iv_exec_1",
              investigation_id="inv_sort_001",
              name="direct_execution: comparison-count benchmark",
              intended_purpose="measure comparison counts",
              fidelity=1,
              execution_status="executed",
              execution_provenance="directly_observed",
              governing_design="ev_design_1",
              actual_result={"returncode": 0, **results},
              actual_cost={"wall_seconds": round(elapsed, 4)},
              created_at=design_time,
              outcome_available_at=exec_time)

    # 4. Record the observation.
    store.add("observation",
              id="obs_ratio_1",
              investigation_id="inv_sort_001",
              intervention_id="iv_exec_1",
              measured_property="insertion_vs_merge_comparison_ratio",
              value=str(results["ratio"]),
              conditions=f"n={n}, seed={seed}, random uniform integers 0-10000",
              instrument="comparison-counting wrappers on pure-Python sort",
              provenance="directly_observed",
              established_scope=f"single input (n={n}, seed={seed})",
              created_at=exec_time)

    # 5. Record finding — scoped to the tested input and seed.
    store.add("knowledge_claim",
              id="kc_sort_1",
              version="1",
              statement=(
                  f"Insertion sort uses {results['ratio']}x more comparisons "
                  f"than merge sort on n={n} random integers, seed={seed} "
                  f"({results['insertion_sort_comparisons']} vs "
                  f"{results['merge_sort_comparisons']})"),
              knowledge_type="scoped_finding",
              category="empirical",
              source_evidence_refs=["obs_ratio_1"],
              derivation_method="investigation",
              applicability_conditions=f"n={n}, seed={seed}, random uniform 0-10000",
              exclusion_conditions=(
                  "other sizes, seeds, or distributions; "
                  "comparison counts ≠ wall-clock performance"),
              adjudication_status="unadjudicated",
              established_scope=f"single input (n={n}, seed={seed})",
              claim_scope=f"insertion vs merge comparison count at n={n}, seed={seed}")

    # 6. Evidence validity.
    store.add("evidence_validity",
              id="evv_1",
              evidence_ref="obs_ratio_1",
              applicable_versions="Python 3.10+",
              applicable_environments="any (pure Python, deterministic)",
              conditions=f"n={n}, seed={seed}",
              known_since=exec_time,
              invalidation_reason="on different n, seed, distribution, or sort implementation")

    problems = store.validate()
    assert not problems, f"Validation failed: {problems}"
    return store_dir


# ---------------------------------------------------------------
# Consume: use StoreAccessor without Investigate
# ---------------------------------------------------------------

def consume_via_accessor(store_dir: Path):
    acc = StoreAccessor(store_dir)
    print(f"\n{'=' * 60}")
    print("INDEPENDENT PRODUCER → ACCESSOR CONSUMER")
    print("=" * 60)

    issues = acc.validate()
    errors = [i for i in issues if i["severity"] == "error"]
    print(f"\n1. Validation: {len(errors)} errors")
    assert len(errors) == 0

    claims = acc.filter("knowledge_claim")
    print(f"2. Claims: {len(claims)}")
    for c in claims:
        print(f"   {c['statement'][:70]}...")
        print(f"   Scope: {c.get('established_scope')}")
        print(f"   Exclusions: {c.get('exclusion_conditions')}")

    chain = acc.support(claims[0]["id"])
    print(f"\n3. Evidence chain:")
    for obs in chain["observations"]:
        if "error" not in obs:
            print(f"   → {obs['measured_property']} = {obs['value']}")
    for evv in chain["evidence_validity"]:
        print(f"   Invalidation: {evv.get('invalidation_reason','N/A')[:70]}")

    impact = acc.impact("obs_ratio_1")
    print(f"\n4. Impact: {len(impact['direct'])} direct, "
          f"completeness={impact['completeness']}")
    for cid, rs in impact["remaining_support"].items():
        print(f"   {cid}: {len(rs['outside_affected'])} refs outside affected set")

    print(f"\n{'=' * 60}")
    print("Round-trip complete. No Investigate CLI was used.")
    print("=" * 60)
    return True


def main():
    store_dir = produce_measurement()
    success = consume_via_accessor(store_dir)
    return 0 if success else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())

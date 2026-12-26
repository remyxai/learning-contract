#!/usr/bin/env python3
"""Executable longitudinal knowledge workflow: acquire → consult → impact → revise.

Walks the full knowledge lifecycle from docs/longitudinal_workflow.md against
a temporary store.  The "experiment" is a deterministic in-process cache
simulation: a seeded workload is replayed at two TTLs, the eviction policy is
changed, and the workload is replayed again.  Every observation value below is
the actual output of that simulation — nothing is hardcoded.

1. Run the pre-change simulation (two TTLs) and record the intervention,
   observations, and knowledge claim backed by the measured hit rates.
2. Validate the store.
3. Consult the store via ConsultationIndex (keyword backend, no network).
4. Assess impact on the observation when the system changes.
5. Run the post-change simulation (same workload, FIFO eviction) and record a
   new intervention + observation; supersede the v1 claim with a v2 backed by
   the new measurement.
6. Re-consult through a FRESH StoreAccessor + ConsultationIndex and confirm
   the superseded claim is excluded.

This is the script run in CI (`.github/workflows/ci.yml`, integration job).
"""
import random
from pathlib import Path
from tempfile import mkdtemp

from learning_contract import Contract, StoreAccessor
from learning_contract.consultation import ConsultationIndex

# Deterministic workload parameters.
SEED = 20261224
N_ACCESSES = 2000
N_KEYS = 50


def simulate_cache(keys, ttl_seconds, eviction="lru"):
    """Deterministic cache simulation. Returns hit_rate."""
    cache = {}  # key -> (value, insert_time)
    hits = 0
    for t, key in enumerate(keys):
        if key in cache:
            _, insert_time = cache[key]
            if t - insert_time < ttl_seconds:
                hits += 1
            else:
                del cache[key]  # expired
        # Always insert/refresh
        if eviction == "lru":
            cache[key] = (True, t)
        elif eviction == "fifo":
            if key not in cache:
                cache[key] = (True, t)
    return hits / len(keys) if keys else 0.0


def generate_workload():
    """Seeded, reproducible access sequence with hot-key skew."""
    rng = random.Random(SEED)
    weights = [1.0 / (i + 1) for i in range(N_KEYS)]  # zipf-like skew
    return [f"key_{i:03d}" for i in rng.choices(range(N_KEYS),
                                                weights=weights,
                                                k=N_ACCESSES)]


def main() -> int:
    # ---- Step 0: run the actual experiment -------------------------------
    workload = generate_workload()

    hit_rate_60s = simulate_cache(workload, ttl_seconds=60, eviction="lru")
    hit_rate_300s = simulate_cache(workload, ttl_seconds=300, eviction="lru")
    # The "system change": the eviction policy is switched to FIFO, and the
    # same workload is replayed at the long TTL.
    hit_rate_post_change = simulate_cache(workload, ttl_seconds=300,
                                          eviction="fifo")

    for label, rate in (("TTL=60s (LRU)", hit_rate_60s),
                        ("TTL=300s (LRU)", hit_rate_300s),
                        ("TTL=300s (FIFO, post-change)", hit_rate_post_change)):
        print(f"Measured cache hit rate, {label}: {rate:.4f}")

    for rate in (hit_rate_60s, hit_rate_300s, hit_rate_post_change):
        assert 0.0 <= rate <= 1.0, f"hit rate out of range: {rate}"

    store_dir = Path(mkdtemp(prefix="lc_longitudinal_"))
    store = Contract(store_dir, create=True)

    conditions = (f"TTL sweep, zipf-skewed workload, {N_KEYS} keys, "
                  f"{N_ACCESSES} accesses, seed={SEED}")

    # ---- Step 1: acquire an evidence-backed finding ----------------------
    # execution_provenance is "directly_observed" because this process actually
    # ran the simulation; the observation values are its real outputs.
    store.add("intervention",
              id="iv_cache_ttl_001",
              investigation_id="inv_cache_ttl",
              name="direct_execution: simulate_cache() TTL sweep",
              intended_purpose="Measure cache hit rate at TTL=300s vs the "
                               "60s baseline",
              fidelity=1,
              execution_status="executed",
              execution_provenance="directly_observed",
              actual_result={"returncode": 0,
                             "hit_rate_ttl_60s": round(hit_rate_60s, 4),
                             "hit_rate_ttl_300s": round(hit_rate_300s, 4)},
              created_at="2026-12-24T10:00:00+00:00",
              outcome_available_at="2026-12-24T10:05:00+00:00")

    store.add("observation",
              id="obs_cache_ttl_hit_rate_60s",
              investigation_id="inv_cache_ttl",
              intervention_id="iv_cache_ttl_001",
              measured_property="cache_hit_rate_at_ttl_60s",
              value=f"{hit_rate_60s:.4f}",
              conditions=conditions,
              instrument="simulate_cache() deterministic cache simulation",
              provenance="directly_observed",
              established_scope=f"single workload shape, {N_KEYS} keys, "
                                f"TTL=60s, seed={SEED}",
              created_at="2026-12-24T10:05:00+00:00")

    store.add("observation",
              id="obs_cache_ttl_hit_rate_300s",
              investigation_id="inv_cache_ttl",
              intervention_id="iv_cache_ttl_001",
              measured_property="cache_hit_rate_at_ttl_300s",
              value=f"{hit_rate_300s:.4f}",
              conditions=conditions,
              instrument="simulate_cache() deterministic cache simulation",
              provenance="directly_observed",
              established_scope=f"single workload shape, {N_KEYS} keys, "
                                f"TTL=300s, seed={SEED}",
              created_at="2026-12-24T10:05:00+00:00")

    store.add("knowledge_claim",
              id="kc_cache_ttl_hit_rate",
              version="1",
              statement=f"Raising cache TTL from 60s to 300s lifts the hit "
                        f"rate from {hit_rate_60s:.4f} to {hit_rate_300s:.4f} "
                        f"on the zipf-skewed workload",
              knowledge_type="scoped_finding",
              category="empirical",
              established_scope=f"single workload shape, {N_KEYS} keys, "
                                f"TTL sweep 60s/300s, seed={SEED}",
              claim_scope="cache TTL tuning for read-heavy workloads",
              source_evidence_refs=["obs_cache_ttl_hit_rate_60s",
                                    "obs_cache_ttl_hit_rate_300s"],
              derivation_method="investigation",
              applicability_conditions="read-heavy workloads with similar "
                                       "key-popularity skew",
              exclusion_conditions="write-heavy or uniform-access workloads; "
                                   "distributed eviction policies",
              adjudication_status="unadjudicated")

    # ---- Step 2: validate ------------------------------------------------
    problems = store.validate()
    assert not problems, f"store validation failed: {problems}"

    # ---- Steps 3-4: consult, then assess impact --------------------------
    acc = StoreAccessor(store_dir)
    index = ConsultationIndex(acc)  # keyword backend: no network, no extras

    results = index.consult(
        "Will raising the cache TTL change the eviction behavior?")
    assert results, "consult returned no candidates"
    assert results[0]["claim"]["id"] == "kc_cache_ttl_hit_rate"
    assert results[0]["claim"]["version"] == "1"
    # Both observations resolve, plus the intervention that produced them.
    assert results[0]["evidence"]["resolved_count"] == 3
    assert not results[0]["evidence"]["unresolved"]
    print(f"Consult: {len(results)} candidate(s), backend="
          f"{results[0]['backend']}, score={results[0]['score']}")

    impact = acc.impact("obs_cache_ttl_hit_rate_300s")
    direct_ids = [d["record"]["id"] for d in impact["direct"]]
    assert "kc_cache_ttl_hit_rate" in direct_ids, (
        f"claim not in direct dependents: {direct_ids}")
    assert impact["completeness"] == "complete"
    print(f"Impact: {len(impact['direct'])} direct dependent(s) "
          f"(completeness={impact['completeness']})")

    # ---- Step 5: revise — supersede rather than delete --------------------
    # The post-change intervention ran the replayed workload, so it too is
    # directly observed.  The replacement observation is recorded BEFORE the
    # v2 claim that references it (dependency order), so the reference never
    # dangles.
    store.add("intervention",
              id="iv_eviction_change_002",
              investigation_id="inv_cache_ttl",
              name="direct_execution: simulate_cache() post-FIFO replay",
              intended_purpose="Re-measure the cache hit rate at TTL=300s "
                               "after the eviction-policy change",
              fidelity=1,
              execution_status="executed",
              execution_provenance="directly_observed",
              actual_result={"returncode": 0,
                             "hit_rate_ttl_300s_post_change":
                                 round(hit_rate_post_change, 4)},
              created_at="2026-12-24T15:55:00+00:00",
              outcome_available_at="2026-12-24T16:00:00+00:00")

    store.add("observation",
              id="obs_cache_ttl_hit_rate_post_change",
              investigation_id="inv_cache_ttl",
              intervention_id="iv_eviction_change_002",
              measured_property="cache_hit_rate_at_ttl_300s_post_eviction_change",
              value=f"{hit_rate_post_change:.4f}",
              conditions=f"post eviction-policy change (FIFO), {conditions}",
              instrument="simulate_cache() deterministic cache simulation",
              provenance="directly_observed",
              established_scope=f"post-eviction-change workload, {N_KEYS} "
                                f"keys, TTL=300s, seed={SEED}",
              created_at="2026-12-24T16:00:00+00:00")

    store.add("knowledge_claim",
              id="kc_cache_ttl_hit_rate_v2",
              version="2",
              statement=f"After the eviction-policy change, TTL=300s yields a "
                        f"hit rate of {hit_rate_post_change:.4f} vs "
                        f"{hit_rate_60s:.4f} at TTL=60s pre-change",
              knowledge_type="scoped_finding",
              category="empirical",
              established_scope=f"post-eviction-change workload, {N_KEYS} "
                                f"keys, seed={SEED}",
              claim_scope="cache TTL tuning for read-heavy workloads",
              source_evidence_refs=["obs_cache_ttl_hit_rate_post_change"],
              derivation_method="investigation",
              applicability_conditions="read-heavy workloads after the "
                                       "eviction-policy change",
              exclusion_conditions="pre-change behavior "
                                   "(see kc_cache_ttl_hit_rate)",
              adjudication_status="unadjudicated",
              supersedes="kc_cache_ttl_hit_rate")

    problems = store.validate()
    assert not problems, f"post-revision validation failed: {problems}"

    # ---- Step 6: re-consult through FRESH access + index ------------------
    # StoreAccessor snapshots the store at construction, so construct a new
    # accessor (and a new index over it) to see the appended records.
    acc_after = StoreAccessor(store_dir)
    index_after = ConsultationIndex(acc_after)

    results_after = index_after.consult(
        "Will raising the cache TTL change the eviction behavior?")
    result_ids = [r["claim"]["id"] for r in results_after]
    assert "kc_cache_ttl_hit_rate" not in result_ids, (
        f"superseded claim still served: {result_ids}")
    assert "kc_cache_ttl_hit_rate_v2" in result_ids, (
        f"superseding claim missing: {result_ids}")
    superseded_visible = any(
        r["claim"]["id"] == "kc_cache_ttl_hit_rate"
        for r in index_after.consult(
            "cache TTL hit rate", top_k=10, min_score=0.0))
    assert not superseded_visible, "superseded claim excluded from consult"
    print(f"Re-consult: {result_ids} (superseded claim excluded)")

    print("Longitudinal workflow: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

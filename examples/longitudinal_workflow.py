#!/usr/bin/env python3
"""Executable longitudinal knowledge workflow: acquire → consult → impact → revise.

Walks the full knowledge lifecycle from docs/longitudinal_workflow.md against
a temporary store:

1. Record an intervention, observation, and knowledge claim.
2. Validate the store.
3. Consult the store via ConsultationIndex (keyword backend, no network).
4. Assess impact on the observation when the system changes.
5. Revise: supersede the claim with a v2 backed by a new observation.
6. Re-consult through a FRESH StoreAccessor + ConsultationIndex and confirm
   the superseded claim is excluded.

This is the script run in CI (`.github/workflows/ci.yml`, integration job).
"""
from pathlib import Path
from tempfile import mkdtemp

from learning_contract import Contract, StoreAccessor
from learning_contract.consultation import ConsultationIndex


def main() -> int:
    store_dir = Path(mkdtemp(prefix="lc_longitudinal_"))
    store = Contract(store_dir, create=True)

    # ---- Step 1: acquire an evidence-backed finding ----------------------
    store.add("intervention",
              id="iv_cache_ttl_001",
              investigation_id="inv_cache_ttl",
              name="external_execution: bench_cache.py TTL sweep",
              intended_purpose="Measure cache hit rate at TTL=300s vs the "
                               "60s baseline",
              fidelity=1,
              execution_status="executed",
              execution_provenance="directly_observed",
              actual_result={"returncode": 0},
              created_at="2026-12-24T10:00:00+00:00",
              outcome_available_at="2026-12-24T10:05:00+00:00")

    store.add("observation",
              id="obs_cache_ttl_hit_rate",
              investigation_id="inv_cache_ttl",
              intervention_id="iv_cache_ttl_001",
              measured_property="cache_hit_rate_at_ttl_300s",
              value="0.82",
              conditions="TTL=300s, read-heavy workload, 10k keys",
              instrument="bench_cache.py hit-rate counter",
              provenance="analytical",
              established_scope="single workload shape, 10k keys, TTL=300s",
              created_at="2026-12-24T10:05:00+00:00")

    store.add("knowledge_claim",
              id="kc_cache_ttl_hit_rate",
              version="1",
              statement="Raising cache TTL from 60s to 300s lifts the hit "
                        "rate from 0.54 to 0.82 on the read-heavy workload",
              knowledge_type="scoped_finding",
              category="empirical",
              established_scope="single workload shape, 10k keys, "
                                "TTL sweep 60s/300s",
              claim_scope="cache TTL tuning for read-heavy workloads",
              source_evidence_refs=["obs_cache_ttl_hit_rate"],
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
    assert results[0]["evidence"]["resolved_count"] == 2  # obs + its intervention
    assert not results[0]["evidence"]["unresolved"]
    print(f"Consult: {len(results)} candidate(s), backend="
          f"{results[0]['backend']}, score={results[0]['score']}")

    impact = acc.impact("obs_cache_ttl_hit_rate")
    direct_ids = [d["record"]["id"] for d in impact["direct"]]
    assert "kc_cache_ttl_hit_rate" in direct_ids, (
        f"claim not in direct dependents: {direct_ids}")
    assert impact["completeness"] == "complete"
    print(f"Impact: {len(impact['direct'])} direct dependent(s) "
          f"(completeness={impact['completeness']})")

    # ---- Step 5: revise — supersede rather than delete --------------------
    # The replacement observation is recorded BEFORE the v2 claim that
    # references it (dependency order), so the reference never dangles.
    store.add("observation",
              id="obs_cache_ttl_hit_rate_post_change",
              investigation_id="inv_cache_ttl",
              intervention_id="iv_cache_ttl_001",
              measured_property="cache_hit_rate_at_ttl_300s_post_eviction_change",
              value="0.61",
              conditions="post eviction-policy change, TTL=300s, "
                         "read-heavy workload, 10k keys",
              instrument="bench_cache.py hit-rate counter",
              provenance="analytical",
              established_scope="post-eviction-change workload, 10k keys, "
                                "TTL=300s",
              created_at="2026-12-24T16:00:00+00:00")

    store.add("knowledge_claim",
              id="kc_cache_ttl_hit_rate_v2",
              version="2",
              statement="After the eviction-policy change, TTL=300s no "
                        "longer lifts the hit rate (0.61 vs 0.60 at TTL=60s)",
              knowledge_type="scoped_finding",
              category="empirical",
              established_scope="post-eviction-change workload, 10k keys",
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

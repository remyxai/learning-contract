#!/usr/bin/env python3
"""Dependency-impact check over the reference-case store (deterministic).

Demonstrates knowledge maintenance: after the RankKV scope correction, the
impact query on the corrected observation must locate exactly the affected
claims — without touching unrelated findings.
"""
import json
import sys
from pathlib import Path

from learning_contract.access import StoreAccessor

store = Path(__file__).parent / "store"


def main():
    acc = StoreAccessor(store)
    impact = acc.impact("obs_rankkv_sensitivity_sweep")
    affected = set(impact.get("remaining_support", {}).keys())
    expected = {"kc_rankkv_reranking_safe_inert", "kc_rankkv_never_worse_guarantee"}
    print(f"impact(obs_rankkv_sensitivity_sweep): affected = {sorted(affected)}")
    assert affected == expected, (
        f"expected exactly {sorted(expected)}, got {sorted(affected)}")
    # the corrected scope must be visible in the observation itself
    obs, rtype, _ = acc.resolve_typed("obs_rankkv_sensitivity_sweep")
    assert rtype == "observation"
    assert "109/20000" in obs["value"] and "0/60000" in obs["value"], (
        "corrected observation must carry the exact hunt enumeration")
    print("DEPENDENCY IMPACT VERIFIED: correction locates exactly the "
          "affected claims; unrelated findings untouched.")


if __name__ == "__main__":
    main()

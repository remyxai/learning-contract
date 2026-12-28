#!/usr/bin/env python3
"""Knowledge-capture postcondition (PRS-1).

Successful knowledge capture is VERIFIABLE, not merely reportable. A capture
counts as complete only when all three postconditions hold:

  1. PERSISTED  — records live in a canonical Contract directory
                  ({record_type}s.jsonl layout), not an ad-hoc file
  2. VALIDATED  — Contract.validate() reports zero normative problems
                  (dangling refs, schema violations, outcome integrity)
  3. ACCESSIBLE — an independent consumer can retrieve the records through
                  the existing consultation interface

Usage:
  python3 capture_and_verify.py <contract_dir> [--consult "query"]

Exit 0 = capture verified. Exit 1 = capture NOT verified (do not report
success). Diagnostics (non-normative, e.g. whitespace ids) are reported
but do not fail verification.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

from learning_contract.access import StoreAccessor
from learning_contract.consultation import ConsultationIndex
from learning_contract.contract import Contract
from learning_contract.schema import RECORD_TYPES

# canonical filenames derived from the LC record-type definitions
# (never hardcoded; matches Contract._path's f"{rtype}s.jsonl" exactly,
# including the non-uniform evidence_validitys.jsonl)
CANONICAL_TYPES = RECORD_TYPES


def check_canonical(d: Path):
    problems = []
    jsonl = {p.name for p in d.glob("*.jsonl")}
    if not jsonl:
        problems.append(f"{d}: no records persisted")
    non_canonical = jsonl - {f"{t}s.jsonl" for t in CANONICAL_TYPES}
    if non_canonical:
        problems.append(
            f"{d}: non-canonical filenames {sorted(non_canonical)} — records "
            "in ad-hoc files are invisible to StoreAccessor/consultation")
    return problems


def check_accessibility(d: Path, query: str):
    problems, notes = [], []
    try:
        idx = ConsultationIndex(StoreAccessor(d))
        results = idx.consult(query)
        n_claims = sum(1 for r in results if "claim" in r)
        if n_claims == 0:
            problems.append(
                f"consultation returned no claims for query {query!r} — "
                "records persisted but not accessible to consumers")
        else:
            notes.append(f"consultation smoke: {n_claims} claim(s) retrievable")
    except Exception as e:
        problems.append(f"consultation transport failed: {type(e).__name__}: {e}")
    return problems, notes


def main():
    d = Path(sys.argv[1])
    query = sys.argv[sys.argv.index("--consult") + 1] if "--consult" in sys.argv else "knowledge"

    if not d.is_dir():
        print(f"CAPTURE NOT VERIFIED: {d} is not a contract directory")
        return 1

    problems = check_canonical(d)

    contract_problems = []
    diag = []
    notes = []
    try:
        c = Contract(d)
        contract_problems = c.validate()
        # diagnostics() ships in LC versions with the id-format proposal;
        # tolerate older versions gracefully
        diag = c.diagnostics() if hasattr(c, "diagnostics") else []
    except Exception as e:
        problems.append(f"validation transport failed: {type(e).__name__}: {e}")
    problems += [f"normative: {p}" for p in contract_problems]

    if not problems:
        acc_problems, notes = check_accessibility(d, query)
        problems += acc_problems
        notes = notes  # display only; accessibility failures already added

    for note in notes:
        print(f"  ok:    {note}")
    for dg in diag:
        print(f"  diag:  {dg}")
    for p in problems:
        print(f"  FAIL:  {p}")

    if problems:
        print(f"\nCAPTURE NOT VERIFIED ({len(problems)} problem(s)) — do not report success")
        return 1
    print(f"\nCAPTURE VERIFIED: canonical persistence + normative validation + consumer accessibility")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

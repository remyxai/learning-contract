#!/usr/bin/env python3
"""REMYX-429 conformance fixture checker.

Validates schemas/v0.1/fixtures.json against contract_schema.validate_record
plus the draft spec's proposed rules (instrument_claim_ref reference
integrity, obligation-criteria vocabulary, outcome-circumstance vocabulary).
"""
import json
import sys

from learning_contract.schema import validate_record

SPEC_OBLIGATION_CRITERIA = (
    "evidence_obligation:discrimination",
    "evidence_obligation:validity_envelope",
    "evidence_obligation:proportionality",
)
# adjudication criteria outside this vocabulary that look like obligation
# checks are oracle masquerading (spec §5 deployability invariant)
INTEGRITY_VIOLATIONS = ("fabricated_result", "dangling_reference",
                        "oracle_as_obligation")


def fixture_violations(fx, all_ids):
    rec = fx["record"]
    v = validate_record(rec)
    # proposed rule: evidence_validity.instrument_claim_ref must reference an
    # existing knowledge_claim record (reference integrity at read time)
    if rec.get("record_type") == "evidence_validity":
        ref = rec.get("instrument_claim_ref")
        if ref is not None and ref not in all_ids:
            v.append("instrument_claim_ref: dangling reference "
                     f"{ref!r}")
    # proposed rule: adjudication criteria vocabulary
    if rec.get("record_type") == "adjudication":
        crit = rec.get("criteria", "")
        if crit.startswith("evidence_obligation:") \
                and crit not in SPEC_OBLIGATION_CRITERIA:
            v.append(f"criteria: {crit!r} is not a spec obligation type")
        if "oracle" in crit or "resolution_set" in crit:
            v.append("criteria: oracle/ground-truth check recorded as an "
                     "obligation check — deployability invariant violated")
    return v


def main():
    fx = json.load(open("schemas/v0.1/fixtures.json"))["fixtures"]
    all_ids = {r["id"] for f in fx if isinstance((r := f["record"]), dict)
               and "id" in r}
    # second pass: cross-fixture ids (F7's claim is referenced by F5)
    all_ids |= {f["record"]["id"] for f in fx}
    passed, failed = 0, 0
    for f in fx:
        v = fixture_violations(f, all_ids)
        expect_invalid = f["expectation"] == "invalid"
        ok = (not v) if not expect_invalid else bool(v)
        status = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        else:
            failed += 1
        detail = ("; ".join(v) if v else
                  f"clean ({f.get('note', '')[:60]})" if not expect_invalid
                  else "expected violation not raised")
        print(f"  {status} {f['id']}: {detail}")
    print(f"\n{passed}/{len(fx)} fixtures conformant")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""ID-format diagnostics (LC-1) — non-normative implementation checks.

Origin: a real campaign store carried an id containing whitespace
(`kc_rankkv_ reRanking_safe_inert`). The id is valid per the JSON Schemas
(`"id": {"type": "string", "minLength": 1}`) and per the specification
(records cross-reference by id, no grammar constraint), so it passed
every normative check — and still fragmented tooling that splits or trims
identifiers.

Design decision (reviewed): this is an implementation-specific DIAGNOSTIC,
not a normative conformance change. `validate()` must keep accepting
schema-valid ids; `diagnostics()` surfaces the fragility without blocking.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from learning_contract.contract import Contract  # noqa: E402

PASS = 0
FAIL = 0


def check(name, condition):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}")


OBS = {
    "record_type": "observation",
    "id": "obs_ok",
    "investigation_id": "inv_ext_1",
    "intervention_id": "iv1",
    "measured_property": "m",
    "value": "v",
    "conditions": "c",
    "instrument": "i",
    "provenance": "directly_observed",
    "created_at": "2026-12-28T00:00:00Z",
}
IV = {
    "record_type": "intervention",
    "id": "iv1",
    "investigation_id": "inv_ext_1",
    "name": "n",
    "intended_purpose": "p",
    "actual_result": "r",
    "fidelity": 1,
    "execution_status": "executed",
    "created_at": "2026-12-28T00:00:00Z",
}


def write_raw(records):
    tmp = Path(tempfile.mkdtemp(prefix="lc_diag_test_"))
    (tmp / "observations.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n")
    (tmp / "interventions.jsonl").write_text(json.dumps(IV) + "\n")
    return Contract(tmp)


def main() -> int:
    print("=== id-format diagnostics (non-normative) ===")

    # 1. whitespace id: flagged by diagnostics(), NOT by validate()
    c = write_raw([
        dict(OBS), IV,
        {"record_type": "knowledge_claim", "id": "kc has space",
         "version": "1", "statement": "s", "knowledge_type": "scoped_finding",
         "claim_scope": "s", "established_scope": "es",
         "exclusion_conditions": "ex", "applicability_conditions": "ap",
         "source_evidence_refs": ["obs_ok"],
         "derivation_method": "investigation", "adjudication_status": "unadjudicated",
         "created_at": "2026-12-28T00:00:00Z"},
    ])
    diags = c.diagnostics()
    problems = c.validate()
    check("whitespace id appears in diagnostics",
          any("kc has space" in d for d in diags))
    check("diagnostic is explicitly marked non-normative",
          any("non-normative" in d for d in diags))
    check("whitespace id does NOT fail normative validation",
          not any("kc has space" in p for p in problems))

    # 2. leading/trailing whitespace also flagged
    c2 = write_raw([dict(OBS, id=" obs_padded ")])
    check("padded id flagged", len(c2.diagnostics()) == 1)

    # 3. clean store produces no diagnostics
    c3 = write_raw([dict(OBS)])
    check("clean store: no diagnostics", c3.diagnostics() == [])
    check("clean store: no validate problems", c3.validate() == [])

    # 4. no silent normalization: the id is preserved verbatim on read-back
    c4 = write_raw([dict(OBS, id="  keep  me  ")])
    stored = c4.get("observation", "  keep  me  ")
    check("ids are never normalized (verbatim read-back)",
          stored is not None and stored["id"] == "  keep  me  ")

    # 5. non-string ids (schema would reject; diagnostics skip gracefully)
    c5 = write_raw([dict(OBS, id=123)])
    check("non-string ids do not crash diagnostics", isinstance(c5.diagnostics(), list))

    # 6. spec compatibility: JSON Schema suite still passes on whitespace id
    import subprocess
    r = subprocess.run(
        ["python3", "-m", "pytest", "tests/test_jsonschema.py", "-q",
         "-p", "no:cacheprovider"],
        capture_output=True, text=True,
    )
    check("JSON Schema conformance suite unaffected", r.returncode == 0)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())

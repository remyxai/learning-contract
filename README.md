# Learning Contract

[![CI](https://github.com/remyxai/learning-contract/actions/workflows/ci.yml/badge.svg)](https://github.com/remyxai/learning-contract/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/learning-contract)](https://pypi.org/project/learning-contract/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Specification: v0.1-alpha](https://img.shields.io/badge/spec-v0.1--alpha-orange.svg)](SPECIFICATION.md)

**An open specification for knowledge acquired through work.**

AI agents and engineering tools generate enormous amounts of information,
but what they learn often remains fragmented across conversations,
experiment logs, execution traces and proprietary memory systems.

The Learning Contract defines a portable representation of evidence,
decisions, scoped findings and the consequences of applying prior
knowledge.

It preserves not just what was learned, but how it was established,
when it applies and what would warrant revising it.

Model-independent. Local-first. No runtime dependencies.

## Install

```bash
pip install learning-contract==0.1.0a1
```

Requires Python 3.10+. Zero runtime dependencies — `pytest` and
`jsonschema` are test-only.

## Quick example

This synthetic example demonstrates how records relate. Conformance
validation checks structural and referential integrity — it does not
establish that the measurements are real or the claims are true.

```python
from learning_contract import Contract, validate_record

# Create a store (one JSONL file per record type)
store = Contract("my_store", create=True)

# Record evidence: a committed experimental design
store.add("evidence",
    id="ev_design", investigation_id="inv_cache",
    kind="design_document", ref="sha256:abc123",
    description="Cache-vs-recompute latency comparison",
    registered_by="agent", registered_at="2026-01-01T00:00:00Z",
    event="committed")

# Record the intervention
store.add_intervention(
    id="int_cache", investigation_id="inv_cache",
    name="add_redis_cache", intended_purpose="reduce p99 latency",
    fidelity=1, execution_status="executed",
    governing_design="ev_design",
    actual_result={"p99_ms": 42},
    created_at="2026-01-01T00:01:00Z")

# Record the baseline observation
store.add("observation",
    id="obs_baseline", investigation_id="inv_cache",
    intervention_id="int_cache",
    measured_property="p99_latency_ms", value=180,
    conditions="synthetic load, 1000 rps, no cache",
    instrument="k6 load test",
    provenance="directly_observed",
    created_at="2026-01-01T00:02:00Z")

# Record the candidate observation
store.add("observation",
    id="obs_cached", investigation_id="inv_cache",
    intervention_id="int_cache",
    measured_property="p99_latency_ms", value=42,
    conditions="synthetic load, 1000 rps, Redis cache enabled",
    instrument="k6 load test",
    provenance="directly_observed",
    created_at="2026-01-01T00:03:00Z")

# Record a scoped knowledge claim citing both observations
store.add("knowledge_claim",
    id="kc_cache", version="1",
    statement="Redis cache reduced p99 from 180ms to 42ms under synthetic load",
    knowledge_type="scoped_finding",
    category="empirical",
    authority_class="encoded_behavior",
    source_evidence_refs=["obs_baseline", "obs_cached"],
    derivation_method="measured",
    established_scope="single region, 1000 rps synthetic load",
    claim_scope="p99 latency reduction with Redis caching",
    applicability_conditions="similar request size and hit rate",
    exclusion_conditions="cross-region or production traffic untested",
    adjudication_status="unadjudicated")

# Validate referential integrity across all records
problems = store.validate()
assert not problems, problems
```

## Record types

| Record | Purpose |
|---|---|
| **DecisionPoint** | Decision-time evidence snapshot, alternatives, selected action, rationale |
| **Intervention** | Experiment or change: purpose, predicted vs observed result, execution status |
| **Observation** | Measured property, value, conditions, instrument, provenance |
| **KnowledgeClaim** | Scoped finding with category, authority, applicability, exclusions |
| **KnowledgeApplication** | Applying a claim to a new decision; assessed applicability and result |
| **Outcome** | Empirical result, epistemic status, engineering disposition |
| **Adjudication** | Independent review: subject, criteria, verdict, supporting evidence |
| **EvidenceValidity** | Validity conditions, environments, invalidation and supersession |
| **Evidence** | Registered artifact with kind, stable content ref, provenance |

The [normative specification](SPECIFICATION.md) defines the design rules,
reference semantics, and temporal integrity requirements. JSON Schemas for
all record types are in [`schemas/v0.1/`](schemas/v0.1/).

## Key operations

```python
# Validate all records and cross-references
problems = store.validate()

# Decision-time replay: reconstruct what was known at a specific decision
projection = store.decision_time_projection("dp_001")

# Learning eligibility: can this store support downstream learning tasks?
eligibility = store.learning_eligibility()
```

## Worked example

[`schemas/v0.1/bundle_fixture.json`](schemas/v0.1/bundle_fixture.json) is
a complete, coherent investigation with all nine record types linked
together. [`fixtures.json`](schemas/v0.1/fixtures.json) contains 21
positive and negative conformance test cases.

## Design rationale

See [DESIGN_RATIONALE.md](DESIGN_RATIONALE.md) for the reasoning behind the
specification's key decisions: why provenance alone isn't sufficient, why
scope and applicability matter, why unknown values are explicitly
represented, and why recording the application of knowledge matters.

## Known limitations

- **v0.1-alpha**: the specification and schemas are subject to change.
- **No semantic search**: record retrieval is by ID or type only.
- **No persistence layer**: the `Contract` class operates on a local
  directory of JSONL files. Production deployments should wrap it.
- **No networking**: the library is offline-only by design.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run tests and contribute
to the specification.

## Security

This is a data format library with no network operations and no runtime
dependencies. Report security issues via
[private advisory](https://github.com/remyxai/learning-contract/security/advisories/new).

## License

MIT — see [LICENSE](LICENSE).

## Lifecycle position

Learning Contract is the knowledge layer of the Remyx engineering lifecycle:
Outrider discovers and implements improvements, Investigate establishes what
justifies an engineering decision, Validate measures consequences — and this
project preserves and exercises the knowledge that work produces.

A worked reference case (brief → implementation branch → independent
verification → validated store → independent retrieval → scoped correction
with dependency impact) lives in [`examples/reference_case/`](examples/reference_case/).
Capability status, stated precisely: Outrider dispatch, Investigate-gated
verification, Learning Contract capture/validation/consultation/impact are
demonstrated end-to-end there; Validate was exercised via standalone
comparison scripts rather than the Validate product (a known integration
gap), and the application decision in the source campaign was human-authored
— the MCP consumer in the example is deterministic and demonstrates
interoperability, not autonomous judgment.

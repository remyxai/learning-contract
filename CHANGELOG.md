# Changelog

## Unreleased

### ID-format diagnostics (non-normative)

`Contract.diagnostics()` flags ids containing whitespace. Compatibility:
the JSON Schemas permit any non-empty string id, so `validate()` still
accepts such stores — this is an implementation-specific diagnostic, not a
conformance change. Ids are never normalized or mutated; rename explicitly
with a repair note. Motivated by a real campaign store where a
whitespace-containing id fragmented evidence chains while passing every
normative check.

## v0.1.0a1 (2026-12-24)

Initial public alpha.

### Record types

Nine record types: DecisionPoint, Intervention, Observation,
KnowledgeClaim, KnowledgeApplication, Outcome, Adjudication,
EvidenceValidity, Evidence.

### Reference implementation

- `Contract` class: typed adders, referential integrity validation,
  decision-time projection, learning eligibility audit.
- stdlib-only runtime (no dependencies).
- One JSONL file per record type.

### Specification

- Normative specification with design rules, reference semantics,
  temporal integrity requirements, evidence kinds, execution provenance,
  registration events, knowledge categories, and authority classes.

### Conformance

- 21 positive and negative conformance fixtures.
- JSON Schemas for all record types plus the bundle envelope.
- Independent schema validation tests (jsonschema library).
- Bundle fixture with all nine record types linked together.

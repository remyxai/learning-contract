# Learning Contract v0.1-alpha — Normative Specification

**Status:** v0.1-alpha  
**Record types:** 9  
**Runtime dependencies:** none (stdlib-only reference implementation)

---

## 1. Purpose

The Learning Contract is a portable, model-independent interchange format
for engineering decisions, evidence, scoped knowledge and their revisions.

It preserves **what has been established, under which conditions, with what
authority, at what measurement fidelity, and what would warrant investigating
it again** — plus the ability to audit, revise, and revalidate it.

The contract does not mandate a particular intelligence, provider, storage
backend, compilation policy or acquisition strategy.

## 2. Record types

Nine record types form the relational model. Each record carries a stable
`id`, a `record_type`, and cross-references by id (never by position or prose).

| Record | Purpose |
|---|---|
| **DecisionPoint** | Decision-time evidence snapshot, objective, uncertainty, eligible alternatives, selected action, policy/version, rationale |
| **Intervention** | Purpose, predicted vs observed result, execution status, actual cost, instrument refs |
| **Observation** | Measured property, value, conditions, instrument, evidence provenance, established scope |
| **KnowledgeClaim** | Scoped finding with category, authority class/ref, established/claim scope, applicability conditions, exclusions, evidence refs, adjudication |
| **KnowledgeApplication** | Claim + target decision refs, assessed applicability, observed result |
| **Outcome** | Empirical result, epistemic status, engineering disposition, downstream outcome |
| **Adjudication** | Subject, criteria, reviewer identity/independence, verdict, supporting evidence |
| **EvidenceValidity** | Applicable versions, conditions, invalidation and supersession |
| **Evidence** | Registered artifact with kind vocabulary, stable content ref, provenance, typed registration event |

## 3. Design rules

1. **Mandatory capture ≠ mandatory availability.** Fields that may be unknown
   carry an explicit `{"status": "unknown"}` marker — never fabricated, never
   silently null. This includes `eligible_actions` on decision points where
   alternatives were not formally proposed (e.g. knowledge-application
   decisions that assessed prior findings rather than selecting interventions).

2. **Unexecuted interventions never acquire outcomes.** `actual_result` is
   UNKNOWN unless `execution_status == "executed"`.

3. **Predictions, observations, and adjudications are separate record types.**
   A predicted outcome never masquerades as a measured one.

4. **Decision-time replay uses only pre-decision evidence.** No post-decision
   information may appear in a decision-time projection.

5. **Knowledge claims are scoped.** Every claim carries applicability conditions,
   exclusion conditions, and evidence refs. Every application is its own record.

6. **Evidence registration is distinct from evidence availability.** A
   registered artifact may be unavailable; the registration itself is knowledge.

7. **Commitment is a typed registration event, not a record kind.** A design
   document's identity (`ref`) is stable across discovered/committed states.

8. **Authority is claim- and decision-dependent, not a universal ranking.**
   A maintainer can authorize an acceptance criterion but cannot override an
   empirical observation or mathematical guarantee.

9. **Compilation and acquisition policies stay outside this specification.**
   Omission of irrelevant knowledge is a valid, representable outcome.

## 4. Reference semantics

References resolve according to the record type and field:

| Field | Resolves to | Notes |
|---|---|---|
| `investigation_id` | External | Not within this contract's scope |
| `evidence_known` | Observation OR Evidence | Decision-time evidence |
| `eligible_actions` | Intervention | Candidates at decision time; may be UNKNOWN when alternatives were not formally proposed (e.g. knowledge-application decisions) |
| `selected_action` | Intervention | May be UNKNOWN |
| `evidence_ref` | Observation OR Evidence | Supporting evidence |
| `source_evidence_refs` | Observation OR Evidence | Claim support |
| `supporting_evidence_refs` | Observation OR Evidence | Adjudication basis |
| `governing_design` | Evidence | Must be a committed design_document |
| `superseded_by` | Same record type | Supersession within a type |
| `duplicate_of` | KnowledgeClaim | Duplicate lifecycle (REMYX-442 interop) |
| `knowledge_claim_id` | KnowledgeClaim | Application target |
| `decision_point_id` | DecisionPoint | |

**governing_design** has additional constraints:
- The referenced Evidence record must have `kind: design_document`
- Its `event` must be `committed`
- Its `registered_at` must precede the governed record's timestamp

## 5. Temporal integrity

Decision-time replay (`decision_time_projection`) reconstructs what was
available at a specific DecisionPoint. It MUST:

- Include only evidence whose timestamp ≤ the decision's timestamp
- Include only evidence listed in the decision's `evidence_known`
- Exclude post-decision intervention results, costs, and execution outcomes
- Return intervention records as they existed at decision time, not their
  current state

## 6. Evidence kinds

Closed vocabulary for `evidence.kind`:

| Kind | Description |
|---|---|
| `source_document` | Original document or report |
| `receipt` | Auditable trust-layer record from an experiment runner |
| `dataset` | Data artifact |
| `repo_state` | Repository snapshot or commit reference |
| `external_tool_output` | Output from a tool outside the investigation |
| `ledger_record` | Record from the investigation's own ledger |
| `design_document` | Pre-registration, experimental design, acceptance criterion |

## 7. Execution provenance

Closed vocabulary for how execution facts are known:

| Provenance | Meaning |
|---|---|
| `directly_observed` | This system ran the intervention itself |
| `tool_attested` | A wrapping tool/runtime reports the facts |
| `actor_reported` | Facts supplied by a human/agent, not independently observed |

## 8. Registration events

| Event | Meaning |
|---|---|
| `discovered` | Ordinary registration (the default when absent) |
| `committed` | The design became binding; `registered_at` = lock moment |

## 8a. Knowledge categories

Claims carry a `category` describing what kind of knowledge they represent:

| Category | Description |
|---|---|
| `empirical` | Established through measurement |
| `explanatory` | Plausible causal mechanism |
| `methodological` | How to resolve uncertainty |
| `normative` | What constitutes an acceptable outcome |
| `intervention` | Available changes and expected consequences |
| `economic` | Whether resolving or intervening is worthwhile |

## 8b. Authority classes

Independently of category, claims carry an `authority_class` describing why
they should be trusted or applied:

| Authority | Description |
|---|---|
| `authorized` | Explicit maintainer/stakeholder requirement |
| `encoded_behavior` | Discovered in existing tests or configurations |
| `historical_intent` | Inferred from previous decisions or PRs |
| `scientific_constraint` | Published theoretical guarantee |
| `agent_proposed` | Candidate criterion requiring adoption |

Authority is **claim- and decision-dependent**, not a universal ranking.
A maintainer can authorize an acceptance criterion but cannot override an
empirical observation or mathematical guarantee.

Historical conventions must not automatically become binding requirements
because an intelligence retrieved them. Discovery never auto-promotes authority.

Normative claims additionally carry `authority_ref` naming the source (test
file, PR body, paper, maintainer statement).

## 8c. Evidence fidelity

Observations carry `established_scope` recording what the measurement
actually establishes at its achieved fidelity. Claims carry both
`established_scope` (the supporting evidence's scope) and `claim_scope`
(what the finding asserts, which may be broader).

A consumer must be able to identify when a claim extends beyond its
supporting evidence.

## 9. Knowledge lifecycle operations

| Operation | Purpose |
|---|---|
| **Capture** | Establish new knowledge |
| **Apply** | Use knowledge in a subsequent decision |
| **Audit** | Challenge whether knowledge is justified |
| **Revalidate** | Assess whether knowledge remains applicable |
| **Revise** | Correct or strengthen knowledge |

A knowledge system compounds errors as readily as it compounds experience.
The contract's value depends on supporting correction, not merely preservation.

### Duplicate lifecycle (`duplicate_of`)

A KnowledgeClaim MAY carry `duplicate_of: <claim id>`, marking THIS record as
a re-captured copy of the referenced claim (the same deterministic capture
identity recorded twice — the producer-side idempotency escape hatch).

- The target MUST exist in the same contract; self-references, cycles, and
  targets that are a materially different claim (statement/knowledge_type
  mismatch) are validation problems.
- A duplicate is RETIRED from the active knowledge set and PRESERVED for
  audit: consumers read `Contract.active_claims()` rather than re-deriving
  lifecycle policy.
- `duplicate_of` NEVER folds distinct provenance: claims with different
  `source_evidence_refs`, applicability or scope are DIFFERENT claims, both
  active. A duplicate is not independent corroboration.
- Retirement is monotonic: a duplicate stays retired even if its canonical
  record is later superseded; correction uses `superseded_by`, which composes.

## 10. Conformance

A conformant producer MUST:
- Emit records matching the schemas in `schemas/v0.1/`
- Maintain referential integrity across records
- Preserve temporal integrity in decision-time projections
- Never fabricate unknown values
- Preserve revision history (supersession, not overwrite)

A conformant consumer MUST:
- Validate record schemas before reliance
- Respect evidence scoping and validity conditions
- Distinguish observations from predictions
- Not treat a previous sufficiency judgment as automatically binding

Conformance fixtures in `schemas/v0.1/fixtures.json` provide positive and
negative test cases.

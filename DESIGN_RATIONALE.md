# Design Rationale

This document explains the reasoning behind the Learning Contract
specification's key decisions. It is intended for implementers, reviewers
and anyone evaluating whether this format fits their use case.

## Why not just provenance?

Provenance (who did what, when) is necessary but not sufficient.

A provenance record can tell you that an experiment was run on Tuesday and
produced a number. It cannot tell you what that number means, under what
conditions it holds, or what would warrant re-running the experiment.

The Learning Contract adds three layers on top of provenance:

1. **Scope**: what does this measurement actually establish? A single-seed
   observation and a distribution-level finding must not become
   interchangeable claims merely because both report the same metric.

2. **Applicability**: under what conditions does this finding apply, and
   what would invalidate it? A claim without exclusion conditions is a
   claim that hasn't been examined carefully.

3. **Application**: when prior knowledge is used in a new decision, the
   application itself is a record — including who assessed applicability,
   what the rationale was, and what would warrant reassessment.

## Why explicit unknown values?

Many fields in engineering records are legitimately unknown at capture
time. A decision point may not expose which alternatives were considered.
An intervention may not have been executed yet. An outcome may depend on
events that haven't happened.

The specification requires these unknowns to be represented as explicit
`{"status": "unknown"}` markers rather than null values, empty strings,
or omitted fields. The status carries a reason:

| Status | Meaning |
|---|---|
| `unknown` | genuinely not known |
| `not_exposed` | the policy or agent did not expose it |
| `not_applicable` | the field does not apply to this record |
| `not_yet` | the event has not happened yet |
| `estimated` | a rough statement, not a measurement |

This matters because a null value is ambiguous — it could mean the
information was never collected, was collected but lost, is not applicable,
or is pending. Each of these has different implications for downstream
reasoning.

## Why separate knowledge categories and authority classes?

Earlier drafts combined "what kind of knowledge" with "why should it be
trusted" into a single field. This produced incoherent results.

An empirical finding (category) can be authorized by a maintainer or
discovered in existing tests (authority). A normative claim (category)
can be proposed by an agent or encode existing behavior (authority).
These are independent dimensions:

- **Category** describes the nature of the knowledge: empirical,
  explanatory, methodological, normative, intervention, or economic.
- **Authority class** describes why it should be trusted: authorized
  by a stakeholder, encoded in existing behavior, inferred from history,
  grounded in published theory, or proposed by an agent.

Authority is claim- and decision-dependent, not a universal ranking. A
maintainer can authorize an acceptance criterion but cannot override an
empirical observation or mathematical guarantee. Discovery never
auto-promotes authority — finding something in the codebase does not
make it a binding requirement.

## Why record knowledge applications?

When a prior finding is used in a new decision, the act of application
is itself knowledge worth preserving. Without it:

- You cannot tell whether a finding was reused or rediscovered.
- You cannot trace which decisions depended on which prior knowledge.
- You cannot identify which decisions need revisiting when prior
  knowledge is revised.
- You cannot distinguish "this finding was assessed as applicable" from
  "this finding was assumed to hold."

The `KnowledgeApplication` record captures: which claim was applied,
to which decision, what applicability assessment was made, what the
rationale was, what it influenced, and what would warrant reassessment.

## Why decision-time projection?

A common failure mode in knowledge systems is contamination: post-hoc
information leaking into the record of what was known at decision time.

The specification requires that decision-time projections use only
evidence that was available before the decision. The
`decision_time_projection()` operation reconstructs what was genuinely
known, including interventions in their pre-execution state.

This enables honest replay: you can audit whether a decision was
justified by the evidence available at the time, not by evidence that
arrived afterward.

## Why outcome integrity?

An unexecuted intervention cannot have an actual result. This seems
obvious, but systems routinely record predicted outcomes in the same
field as measured ones, or fill in "expected" results before execution.

The specification enforces: `actual_result` is `{"status": "unknown"}`
unless `execution_status == "executed"`. Predictions, observations, and
adjudications are separate record types — a predicted outcome never
masquerades as a measured one.

## Why commitment as a registration event?

A design document exists before it becomes binding. The same artifact
(identified by its content `ref`) can be `discovered` and later
`committed`. The commitment is a registration event, not a different
kind of record.

This means interventions can reference the specific committed version
of the design they were governed by, and the system can verify temporal
precedence: the commitment must precede the governed intervention.

## What this specification does not do

- **No query language or semantic search.** Records are retrieved by ID
  and type. Discovery and selection are left to consuming tools.
- **No persistence backend.** The reference implementation uses local
  JSONL files. Production systems should provide their own storage.
- **No acquisition or compilation policy.** What knowledge to capture,
  when to stop, and how to prioritize — these are tool-level decisions,
  not format-level ones.
- **No model-specific features.** The format is model-independent.
  Any producer that emits valid records and maintains integrity is
  conformant.

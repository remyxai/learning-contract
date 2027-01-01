#!/usr/bin/env python3
"""Learning contract v0.1-alpha — nine record types.

Model-independent, relational, stdlib-only. Every record is a dict with:
  - a stable `id`
  - a `record_type` from this module
  - `created_at`
  - cross-references by id (never by position or prose)

Design rules (from LC-1's audit findings and the Dec-20 review):

  1. Mandatory capture != mandatory availability. Fields that may legitimately
     be unknown are typed `UNKNOWN` here and stored as explicit
     {"status": "unknown"} markers — never fabricated, never silently null.
  2. Unexecuted interventions never acquire outcomes. `actual_result` is
     UNKNOWN unless `execution_status == "executed"`.
  3. Predictions, observations, and adjudications are separate record types —
     a predicted outcome never masquerades as a measured one.
  4. Decision points record the evidence they were made under (references to
     observation ids), enabling temporal replay: no post-decision information
     may appear in a decision-time projection.
  5. Knowledge claims are scoped (applicability + exclusion conditions) and
     every application of a claim is its own record with its own adjudication.
"""

RECORD_TYPES = (
    "decision_point",
    "intervention",
    "observation",
    "knowledge_claim",
    "knowledge_application",
    "outcome",
    "adjudication",
    "evidence_validity",
    "evidence",
)

# Explicit unknown-value marker. Stored as {"status": <reason>} in records.
UNKNOWN_STATUSES = (
    "unknown",            # the information genuinely is not known
    "not_exposed",        # the policy/agent did not expose it (e.g. selection probability)
    "not_applicable",     # the field does not apply to this record
    "not_yet",            # the event has not happened yet (e.g. downstream outcome)
    "estimated",          # a qualitative or rough statement, not a measurement
)

# Per-type field specification. Each field: (required, may_be_unknown)
# required=True  -> the field must be present and populated (or an explicit
#                    UNKNOWN marker if may_be_unknown)
# may_be_unknown  -> the field accepts {"status": ...} in place of a value
SCHEMAS = {
    "decision_point": {
        "id": (True, False),
        "investigation_id": (True, False),
        "sequence": (True, False),
        "objective": (True, False),
        "evidence_known": (True, False),      # list of observation ids known at decision time
        "uncertainty_summary": (True, False),  # what remained unresolved at this moment
        "eligible_actions": (True, True),      # list of intervention ids, or UNKNOWN
                                              # when alternatives were not formally proposed
                                              # (e.g. knowledge-application decisions)
        "selected_action": (True, True),       # intervention id, or UNKNOWN if deferred/none
        "selection_rationale": (True, True),
        "selection_policy": (True, False),
        "selection_policy_version": (True, False),
        "selection_probability": (False, True),  # only if the policy exposes it
        "expected_information_gain": (False, True),  # qualitative statement is fine
        # trajectory-economics extension (LC-3c audit, Dec-20): the retrieval act.
        # Populated when the agent searched prior experience at this decision;
        # {"status": "not_exposed"} when the policy didn't log it.
        "retrieval_events": (False, True),    # [{query, returned_claim_ids, considered, applied}]
        "created_at": (True, False),
    },
    "intervention": {
        "id": (True, False),
        "investigation_id": (True, False),
        "name": (True, False),
        "intended_purpose": (True, False),
        # trajectory-economics extension: the hypotheses this intervention was
        # selected to address (stable string ids, e.g. "hyp_cache_ttl").
        "hypotheses_addressed": (False, False),
        "predicted_outcome": (False, True),   # marked as a PREDICTION, never a measurement
        "expected_cost": (False, True),
        "fidelity": (True, False),
        "execution_status": (True, False),    # proposed | selected | executed | deferred | abandoned
        # Round-12 provenance vocabulary (reviewer): how the execution facts
        # are KNOWN. Mechanical preservation of what was supplied is not
        # independent observation of the execution.
        #   directly_observed — this system ran the intervention itself
        #   tool_attested     — a wrapping tool/runtime reports the execution
        #                       and its facts (test runner exit codes, CI logs)
        #   actor_reported    — a human/agent SUPPLIED the facts (CLI flags,
        #                       prose); preserved mechanically, not observed
        "execution_provenance": (False, False),
        # Round-13 prereg binding (reviewer): temporal precedence alone cannot
        # establish that an intervention was performed under a particular
        # preregistration — each intervention explicitly names the committed
        # design version that governs it (an evidence id whose registration
        # event is "committed"). Cross-record check: the referenced evidence
        # must exist and carry event=committed.
        "governing_design": (False, False),
        "decision_point_id": (False, True),   # the DP that selected it, if any
        "actual_result": (True, True),        # UNKNOWN unless executed — never fabricated
        # cost convention (LC-3c audit): dict with named units
        # {reasoning_tokens, api_usd, compute_minutes, wall_minutes}; omit N/A units
        "actual_cost": (False, True),
        "created_at": (False, False),         # when the intervention was proposed/recorded
        # outcome_available_at: when the execution results became known.
        # Distinct from created_at (proposal time) — an experiment proposed
        # before a decision may complete afterward. Decision-time replay uses
        # this to determine whether results were genuinely available.
        # When absent AND execution_status == "executed", replay falls back
        # to created_at (the common case where proposal and completion are
        # recorded in one act).
        "outcome_available_at": (False, False),
    },
    "observation": {
        "id": (True, False),
        "investigation_id": (True, False),
        "intervention_id": (True, False),     # which intervention produced this
        "measured_property": (True, False),
        "value": (True, False),
        "conditions": (True, False),
        "instrument": (True, False),
        "provenance": (True, False),
        # trajectory-economics extension: what this observation actually resolved.
        # Absent/empty = carried no discriminating content (the signal for
        # derivable redundancy — never a capture-time wastefulness label).
        "discriminates": (False, False),     # {resolved_uncertainty, eliminated_hypotheses,
                                              #  discriminated_between}
        # Round-19: what this measurement actually establishes at its
        # achieved fidelity. A single-seed observation and a distribution-
        # level finding must not become interchangeable claims merely
        # because both report the same metric.
        "established_scope": (False, False),  # e.g. "single seed, 150 points" or
                                              # "10-seed distribution"
        "created_at": (True, False),
        "superseded_by": (False, False),     # observation id, if superseded
    },
    "knowledge_claim": {
        "id": (True, False),
        "version": (True, False),
        "statement": (True, False),
        "knowledge_type": (True, False),      # raw_observation | scoped_finding | mechanism |
                                              # general_principle | applicability_condition |
                                              # hard_negative | suggested_intervention
        # Round-19 campaign refinement: category and authority are SEPARATE
        # dimensions. Category describes what KIND of knowledge; authority
        # describes WHY it should be trusted or applied.
        "category": (False, False),           # empirical | explanatory | methodological |
                                              # normative | intervention | economic
        "authority_class": (False, False),    # authorized | encoded_behavior |
                                              # historical_intent | scientific_constraint |
                                              # agent_proposed
        "authority_ref": (False, False),      # source of authority (test file, PR, paper,
                                              # maintainer statement) when category=normative
        # Round-19: measurement scope ≠ claim scope. A consumer must be able
        # to identify when a claim extends beyond its supporting evidence.
        "established_scope": (False, False),  # what the supporting evidence actually
                                              # establishes (e.g. "150 observations, seed 42")
        "claim_scope": (False, False),        # what the finding asserts (may be broader)
        "source_evidence_refs": (True, False),   # observation ids or evidence ids
        "derivation_method": (True, False),
        "applicability_conditions": (True, False),
        "exclusion_conditions": (True, False),
        "adjudication_status": (True, False),  # unadjudicated | adjudicated | disputed
        "supersedes": (False, False),           # knowledge_claim id
        # REMYX-442 interop: marks THIS record as a re-captured copy of the
        # referenced claim (deterministic capture identity). Retires the
        # record from the active set (see Contract.active_claims) while
        # keeping it historically inspectable. Never used for distinct
        # provenance — different source refs are a DIFFERENT claim.
        "duplicate_of": (False, False),         # knowledge_claim id
    },
    "knowledge_application": {
        "id": (True, False),
        "knowledge_claim_id": (True, False),
        "knowledge_claim_version": (True, False),
        "target_decision_id": (True, False),   # decision_point id
        "applicability_assessment": (True, False),  # applicable | inapplicable | uncertain
        "applicability_rationale": (True, False),
        "action_influenced": (True, True),
        "revalidation_required": (True, False),
        "observed_result": (False, True),
        "adjudicated_applicability": (False, True),
        "realized_decision_impact": (False, True),
    },
    "outcome": {
        "id": (True, False),
        "investigation_id": (True, False),
        "empirical_result": (True, False),       # what was measured/established
        "epistemic_status": (True, False),       # established_within_conditions | contested | ...
        "engineering_disposition": (True, False), # adopt | reject | scope_limit | route | ...
        "downstream_outcome": (True, True),      # often "not_yet"
        "basis": (True, False),                  # measured | deterministic | review
        "supersedes": (False, False),
    },
    "adjudication": {
        "id": (True, False),
        "subject_type": (True, False),   # knowledge_claim | knowledge_application | outcome | decision_point
        "subject_id": (True, False),
        "criteria": (True, False),
        "reviewer": (True, False),       # agent identity or "human:<name>"
        "independence": (True, False),   # independent | same_agent | human_review
        "verdict": (True, False),
        "supporting_evidence_refs": (True, False),
        "created_at": (True, False),
    },
    "evidence_validity": {
        "id": (True, False),
        "evidence_ref": (True, False),     # observation id or evidence id
        "applicable_versions": (True, False),
        "applicable_environments": (True, False),
        "conditions": (True, False),
        "known_since": (True, False),
        "superseded_by": (False, False),   # evidence_validity id
        "invalidation_reason": (False, False),
    },
    # Evidence registration: an observation is a particular
    # KIND of evidence, not a synonym for evidence — real engineering
    # capture produces source documents, receipts, repo states and external
    # tool outputs that are not measurements.
    #
    # Identity vs registration (round-11 refinement): the ARTIFACT identity
    # is `ref` (stable content sha — the same benchmark report discovered
    # independently by two investigations yields two registration records
    # sharing one ref); the REGISTRATION is the record itself
    # (investigation membership, who registered, when). Actor distinction
    # is preserved where known: produced_by (who created the artifact) vs
    # registered_by (who brought it into the system); the interpreting
    # actor is attributed downstream on knowledge_claim/adjudication.
    "evidence": {
        "id": (True, False),
        "investigation_id": (True, False),   # registration membership
        "kind": (True, False),       # closed vocabulary (what the artifact IS):
                                     # source_document | receipt | dataset |
                                     # repo_state | external_tool_output |
                                     # ledger_record | design_document
                                     # (round-13 refinement: commitment is NOT
                                     # a kind — it is a typed REGISTRATION EVENT
                                     # on the design_document artifact)
        "ref": (True, False),        # STABLE artifact identity — content sha
                                     # where available; shared refs across
                                     # investigations are the same artifact
        "description": (True, False),
        "produced_by": (False, True),  # who/what created the artifact
                                       # (UNKNOWN where unknowable)
        "registered_by": (True, False),  # actor that registered it
        "registered_at": (True, False),
        # Round-13 refinement (reviewer): commitment describes what HAPPENED
        # to an artifact, not what the artifact intrinsically is — so it is a
        # typed registration event, not an evidence kind. The design document
        # remains the same artifact whether it is discovered, reviewed or
        # committed; its identity (ref) is stable across those events.
        # Optional; absent = an ordinary registration (discovery/ingest).
        # The commitment event's registered_at is the commitment moment.
        "event": (False, False),
        "superseded_by": (False, False),   # evidence id, if superseded
    },
}


# Closed vocabulary for how execution facts are known (round 12). The
# knowledge layer's integrity depends on this distinction being data, not
# prose. "derived" assessments (claims, adjudications, audits) are not
# executions and carry their own attribution downstream (derivation_method,
# reviewer) — they never masquerade as execution facts.
EXECUTION_PROVENANCE = (
    "directly_observed",   # this system ran the intervention itself
    "tool_attested",       # a wrapping tool/runtime reports the execution facts
    "actor_reported",      # the facts were supplied by a human/agent, preserved
                           # mechanically but not independently observed
)

# Closed vocabulary for typed registration events (round 13). Commitment
# describes what happened to an artifact, not what the artifact is — the
# design_document's identity (ref) is stable across discovered/committed.
REGISTRATION_EVENTS = (
    "discovered",   # ordinary registration (the default when absent)
    "committed",    # the design became binding (registered_at = lock moment)
)

# Knowledge category and authority are separate dimensions.
KNOWLEDGE_CATEGORIES = (
    "empirical",        # established through measurement
    "explanatory",      # plausible causal mechanism
    "methodological",   # how to resolve uncertainty
    "normative",        # what constitutes an acceptable outcome
    "intervention",     # available changes and expected consequences
    "economic",         # whether resolving/intervening is worthwhile
)

AUTHORITY_CLASSES = (
    "authorized",           # explicit maintainer/stakeholder requirement
    "encoded_behavior",     # discovered in existing tests/configs
    "historical_intent",    # inferred from previous decisions/PRs
    "scientific_constraint", # published theoretical guarantee
    "agent_proposed",       # candidate requiring adoption
)


def validate_record(record: dict) -> list:
    """Return a list of violations (empty = valid). Checks: record type,
    required fields present and populated, unknown-markers well-formed,
    and outcome integrity (unexecuted interventions never carry results)."""
    rtype = record.get("record_type")
    if rtype not in SCHEMAS:
        return [f"unknown record_type: {rtype}"]
    violations = []
    if rtype == "intervention":
        status = record.get("execution_status")
        result = record.get("actual_result")
        is_unknown = isinstance(result, dict) and "status" in result
        if status != "executed" and result is not None and not is_unknown:
            violations.append(
                "actual_result: outcome integrity violated — unexecuted "
                "intervention carries a fabricated result")
        prov = record.get("execution_provenance")
        if prov is not None and prov not in EXECUTION_PROVENANCE:
            violations.append(
                f"execution_provenance: {prov!r} not in "
                f"{EXECUTION_PROVENANCE}")
    if rtype == "evidence":
        event = record.get("event")
        if event is not None and event not in REGISTRATION_EVENTS:
            violations.append(
                f"event: {event!r} not in {REGISTRATION_EVENTS}")
        kind = record.get("kind")
        if kind is not None:
            EVIDENCE_KINDS = ("source_document", "receipt", "dataset",
                              "repo_state", "external_tool_output",
                              "ledger_record", "design_document")
            if kind not in EVIDENCE_KINDS:
                violations.append(
                    f"kind: {kind!r} not in {EVIDENCE_KINDS}")
    if rtype == "knowledge_claim":
        cat = record.get("category")
        if cat is not None and cat not in KNOWLEDGE_CATEGORIES:
            violations.append(
                f"category: {cat!r} not in {KNOWLEDGE_CATEGORIES}")
        auth = record.get("authority_class")
        if auth is not None and auth not in AUTHORITY_CLASSES:
            violations.append(
                f"authority_class: {auth!r} not in {AUTHORITY_CLASSES}")
    if rtype == "adjudication":
        subj = record.get("subject_type")
        ADJUDICATION_SUBJECTS = ("knowledge_claim", "knowledge_application",
                                 "outcome", "decision_point")
        if subj is not None and subj not in ADJUDICATION_SUBJECTS:
            violations.append(
                f"subject_type: {subj!r} not in {ADJUDICATION_SUBJECTS}")
    for field, (required, may_be_unknown) in SCHEMAS[rtype].items():
        value = record.get(field)
        if isinstance(value, dict) and "status" in value:
            if not may_be_unknown:
                violations.append(f"{field}: unknown-marker not allowed for this field")
            elif value["status"] not in UNKNOWN_STATUSES:
                violations.append(
                    f"{field}: bad unknown status {value['status']!r}")
            continue
        if required and value in (None, "", [], {}):
            violations.append(f"{field}: required and empty")
    return violations

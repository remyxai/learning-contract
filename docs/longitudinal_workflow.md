# Longitudinal Knowledge Workflow

This guide demonstrates the complete knowledge lifecycle using
Investigate and Learning Contract: acquire → preserve → consult →
assess impact → revalidate → revise.

## Prerequisites

```bash
pip install learning-contract[mcp,consult]
pip install investigate  # optional, for structured investigation
```

## 1. Acquire an evidence-backed finding

Conduct an engineering investigation and establish a scoped finding:

```python
from learning_contract.contract import Contract

store = Contract("./my_project_knowledge", create=True)

# Record what you investigated
store.add("intervention",
    id="inv_sa_vectorized_001",
    description="Tested numpyro SA vectorized chains vs sequential",
    execution_provenance="directly_observed")

# Record what you observed
store.add("observation",
    id="obs_sa_crash_001",
    statement="SA vectorized model-path crashes at init",
    measured_property="vectorized_chain_correctness",
    value="crash",
    governing_intervention="inv_sa_vectorized_001",
    provenance="directly_observed")

# Record the knowledge claim with scope
store.add("knowledge_claim",
    id="kc_sa_vectorized_crash",
    statement="SA with a model crashes at init for vectorized chains "
              "because SA.init collapses rng_key_init_model to a single key",
    category="empirical",
    established_scope="numpyro SA with model arg, vectorized chains, "
                      "num_chains>1; reproduces on PyPI 0.19.0",
    exclusion_conditions="potential_fn path with user-supplied batched "
                         "init_params; sequential or parallel chain_method",
    applicability_conditions="any numpyro SA usage with model + vectorized chains",
    source_evidence_refs=["obs_sa_crash_001"],
    adjudication_status="unadjudicated")
```

## 2. Preserve and serve via MCP

Start the MCP server over your knowledge store:

```bash
python -m learning_contract.mcp_server ./my_project_knowledge
```

Or configure in Claude Code's settings:

```json
{
    "mcpServers": {
        "my-project-knowledge": {
            "type": "stdio",
            "command": "python",
            "args": ["-m", "learning_contract.mcp_server",
                     "./my_project_knowledge"]
        }
    }
}
```

The server exposes 8 tools:
- `lc_resolve`, `lc_dependents`, `lc_support`, `lc_filter`, `lc_validate`,
  `lc_impact` — deterministic access and dependency analysis
- `lc_consult` — query knowledge about a specific uncertainty
- `lc_what_do_we_know` — browse knowledge related to a topic

## 3. Consult during a subsequent investigation

When reviewing a new change to the same system, the investigating agent
can query accumulated knowledge:

```
lc_consult("What issues exist with SA vectorized chains in numpyro?")
```

Returns:
```json
{
    "status": "candidates_found",
    "count": 1,
    "backend": "embedding",
    "candidates": [{
        "claim": {
            "id": "kc_sa_vectorized_crash",
            "statement": "SA with a model crashes at init for vectorized chains..."
        },
        "score": 0.71,
        "backend": "embedding",
        "limitations": {
            "scope": "numpyro SA with model arg, vectorized chains...",
            "exclusions": "potential_fn path...",
            "applicability": "any numpyro SA usage with model + vectorized chains"
        }
    }],
    "caveat": "Scores indicate retrieval relevance, not applicability."
}
```

The agent can then verify whether this finding applies to the current context
and skip redundant investigation if it does.

## 4. Assess impact after a change

When code changes land, use `lc_impact` to trace what's affected:

```
lc_impact("kc_sa_vectorized_crash")
```

Returns the dependency graph: which observations, interventions, and downstream
knowledge applications depend on this claim.

## 5. Selectively revalidate

After a fix lands (e.g., PR #2521 fixes vectorized SA), the agent verifies
each prior finding against the fix rather than re-investigating from scratch:

- **Unaffected:** findings about other samplers remain valid
- **Addressed:** the crash finding is now fixed — supersede it
- **New evidence needed:** test the fix's completeness

## 6. Revise knowledge

```python
# Supersede the crash finding with the fix verification
store.add("knowledge_claim",
    id="kc_sa_fix_verified",
    statement="PR #2521 completely fixes vectorized SA chains. "
              "All five pre-fix defects are addressed.",
    category="empirical",
    established_scope="numpyro SA at commit 46bc7a74",
    supersedes="kc_sa_vectorized_crash",
    source_evidence_refs=["obs_fix_verification_001"],
    adjudication_status="unadjudicated")
```

The superseded claim is excluded from future consultation results.
`lc_validate` checks that supersession chains are consistent.

## The economic mechanism

In a controlled study across four successive engineering investigations:

| Round | Fresh investigation | Knowledge-enabled |
|---|---:|---:|
| R0: Initial investigation | 56 calls | 36 calls |
| R1: Verify a fix | 58 calls | 34 calls |
| R2: Assess a related sampler | 21 calls | 18 calls |
| R3: Verify an infrastructure change | 101 calls | 37 calls |
| **Cumulative** | **236 calls** | **125 calls (47% fewer)** |

Decision quality was equivalent across all rounds. The largest savings
came from knowledge maintenance — assessing which prior findings remain
valid after a change, rather than re-investigating everything.

**Knowledge reduces the scope of the problem that intelligence needs to solve.**

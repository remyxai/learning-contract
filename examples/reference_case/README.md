# Reference case: a fidelity-loop lifecycle, end to end

A minimal, self-contained example of the Remyx engineering lifecycle using
one real case — porting the `pwling_v2` causal-ordering heuristic
(arXiv:2409.05500) into the `lingam` package — plus the knowledge-maintenance
story of a scoped correction from a second case (RankKV).

Everything here runs locally with no model inference. An outsider can
inspect the full chain: candidate → implementation → verification →
validated knowledge store → independent retrieval → correction with
dependency impact.

## The lifecycle this demonstrates

| Stage | What happened | Where to look |
|---|---|---|
| Candidate discovery | A dispatch brief pinned the method's exact mechanism (formulas, index orientation, skip conditions) | the brief pattern is described in the Outrider docs |
| Implementation | A coding agent implemented `measure="pwling_v2"` in DirectLiNGAM from the brief alone — the execution environment could not fetch the reference repo | fork branch `remyx-recommendation/design-brief-outrider-brief-pwling-v2-pr`, commit `5907d68` |
| Investigation | An auditor compared behavior against the authors' own fork: 20/20 causal-order agreement on random DAGs, the m=2 no-approximation property held 20/20, and a known dense-DAG inversion reproduced identically | `store/observations.jsonl` → `obs_pwling_v2_equivalence` |
| Knowledge capture | Findings captured as Learning Contract records with explicit provenance | `store/` (18 records) |
| Independent access | A deterministic MCP client (no inference) boots the store's MCP server and retrieves claims | `mcp_fresh_consumer.py` |
| Correction + maintenance | A second case's "never-worse" conclusion was scope-corrected during an evidence audit (rarity-perturbed hunts showed 5/20000 and 109/20000 regressions; the guarantee holds exactly for the attention-only subset); dependency impact located the affected claims | `store/observations.jsonl` → `obs_rankkv_sensitivity_sweep`; `lc_impact` |

## Run it

```bash
# the store, validation, consultation, and impact checks run against the
# released package (0.1.0a2); `Contract.diagnostics()` additionally requires
# installing from source at or after commit with PR #9
pip install learning-contract[mcp] && pip install mcp

# capture postcondition: canonical persistence + normative validation +
# consumer accessibility — prints CAPTURE VERIFIED only if all three hold
python capture_and_verify.py store --consult "mechanism fidelity reference implementation"

# independent retrieval over real MCP transport (deterministic client)
python mcp_fresh_consumer.py
```

Expected: 18 records, zero `Contract.validate()` problems, consultation
returns the pinned-brief and equivalence claims, and the fresh client
discovers the store's tool surface from scratch.

## What this example deliberately does NOT claim

- **Interop ≠ judgment.** The MCP consumer here is deterministic; it
  demonstrates that an independent consumer can discover and retrieve the
  records. No claim is made that an agent autonomously selected and applied
  this knowledge (the application decision in the source campaign was
  human-authored).
- **Validate is manually bridged.** The numeric/behavioral comparisons were
  standalone scripts, not the Validate product; a reference-comparison
  interface remains an open gap.
- **Economics unestablished.** Dispatch costs are known; net economic value
  of the lifecycle is not.
- **Simulation evidence is labeled as such.** The RankKV observations carry
  `provenance: actor_reported` with the simulation conditions inline; the
  correction demonstrates scoped findings, not new measurements.

## Files

- `store/` — curated Learning Contract store (canonical
  `{record_type}s.jsonl` layout; 6 interventions, 6 observations, 6 claims;
  provenance fields preserved; cost figures redacted).
- `capture_and_verify.py` — the capture postcondition: do not report a
  successful capture until it persists canonically, validates normatively,
  and is retrievable by a consumer.
- `mcp_fresh_consumer.py` — deterministic MCP stdio client; discovers the
  server's tools and retrieves claims with zero prior context.

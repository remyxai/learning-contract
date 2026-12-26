# Longitudinal Knowledge Workflow

This guide is an executable walkthrough of the knowledge lifecycle:
acquire → validate → serve → consult → assess impact → revalidate → revise.

## Motivation

An engineering organization re-investigates the same questions because the
findings of past investigations are never captured in a form a later
investigation can retrieve, trust, and check for scope. Learning Contract is
a minimal relational store (one JSONL file per record type, stdlib-only) that
makes findings first-class records: scoped, evidence-backed, versioned, and
revisable. The MCP adapter exposes the store read-only to any coding agent,
so an agent mid-investigation can consult prior findings the same way it
reads a file — including through the optional `lc_consult` tool when
consultation is enabled.

The measured benefit in our own use is real but **preliminary**: it comes
from a **single codebase** and a small number of investigation rounds. R0
showed approximately 36% fewer tool calls for the knowledge arm before any
accumulated knowledge was available, establishing a baseline variability that
must be considered when interpreting subsequent rounds. Treat the savings
figure below as one data point, not a benchmark. Two
caveats when generalizing it: the tables count **tool calls, not dollars**
(token mix and per-call cost differ across rounds), and the comparison
assumes findings stay in scope — a stale or wrong claim costs investigation
time to catch, which is why the revision step below is part of the loop, not
an afterthought.

## Prerequisites

```bash
pip install learning-contract[mcp]
```

## Step 1 — Acquire an evidence-backed finding

Conduct an investigation, then record what was done, what was measured, and
what was concluded. `Contract.add` takes the record type positionally and
every schema field as a keyword argument. Records must be created in
dependency order — an observation references the intervention that produced
it, and a claim references the observations that support it. `add()` validates
each record against the schema and raises `ContractError` on a missing
required field, an unknown value, or a duplicate id.

## Step 2 — Validate the store

`validate()` re-checks every record against the schema plus referential
integrity — dangling `source_evidence_refs`, dangling `supersedes`, and
claim-version mismatches all surface here.

## Step 3 — Serve the store over MCP

```bash
python -m learning_contract.mcp_server ./my_project_knowledge
```

Or configure it for an MCP client:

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

The server exposes the six deterministic access tools (`lc_resolve`,
`lc_dependents`, `lc_support`, `lc_filter`, `lc_validate`, `lc_impact`) plus,
by default, two consultation tools (`lc_consult`, `lc_what_do_we_know`).
Pass `--no-consultation` to serve only the core six.

The server **holds a snapshot of the store taken at startup** — records
appended after launch are not visible to a running server. Restart it to
pick up new records.

## Step 4 — Consult during a later investigation

The consultation index is usable directly from Python (this is the same
index the MCP tools wrap). The default backend is keyword matching — no
network activity, no extra dependencies; pass `embedding_model="..."`
to opt into embedding retrieval.

Two things to check before relying on any returned finding: the claim's
`limitations` (scope/exclusions/applicability) against your current
context, and `evidence.unresolved` — a claim whose evidence references
don't resolve is returned with the gap reported rather than hidden.
Scores indicate retrieval relevance, not applicability.

The index is built once at construction, over the snapshot its
`StoreAccessor` took at *its* construction. Appending records to the
underlying store does not refresh that snapshot, so `index.rebuild()`
re-filters the same stale records — it does not reload from disk. To pick
up newly appended records, construct a fresh `StoreAccessor` and a fresh
`ConsultationIndex` over it (or restart the MCP server, per Step 3).

## Step 5 — Assess impact when the system changes

When code changes land, trace what recorded knowledge depends on the
changed behavior. `impact()` identifies the records that reference a record,
directly or transitively — it flags candidates for assessment; it does
**not** decide that they are invalidated. Each flagged claim still needs a
human or agent judgment against the actual change.

## Step 6 — Revalidate and revise: supersede rather than delete

After the change, run the new measurement (the revalidation) and compare it
against the pre-change observation the claim was built on. Then record the
new finding and supersede the old one. Never delete or edit in place —
stores are append-only. Records must be created in dependency order
(Step 1), so the replacement observation is recorded **before** the v2
claim that references it — otherwise `source_evidence_refs` dangles and
`validate()` fails. Because the v2 claim states a comparison between the
pre-change and post-change measurements, its `source_evidence_refs` cite
**both** observations.

`store.validate()` confirms the supersession reference resolves. The
superseded claim is excluded from later `consult()` results (and from
`lc_consult`), while remaining in the store for replay.

For the complete executable version with actual measurements, see
`examples/longitudinal_workflow.py`. Run it with:
`python examples/longitudinal_workflow.py`

## What it saved us

From our controlled comparison across four successive engineering
investigations on one codebase (see the caveats above — preliminary,
n=1 codebase, noisy per-round counts, calls ≠ dollars):

| Round | Fresh investigation | Knowledge-enabled |
|---|---:|---:|
| R0: Initial investigation | 56 calls | 36 calls |
| R1: Verify a fix | 58 calls | 34 calls |
| R2: Assess a related component | 21 calls | 18 calls |
| R3: Verify an infrastructure change | 101 calls | 37 calls |
| **Cumulative** | **236 calls** | **125 calls (47% fewer)** |

Decision quality was equivalent across rounds. The largest savings came
from knowledge maintenance — assessing which prior findings remain valid
after a change (Steps 5–6), rather than re-investigating from scratch.

**Knowledge reduces the scope of the problem that intelligence needs to solve.**

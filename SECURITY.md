# Security Policy

## Scope

Learning Contract is a data format library. It validates and stores
structured records in local JSONL files. It has no network operations,
no runtime dependencies, and no code execution capabilities.

## Reporting

Report security issues via
[private advisory](https://github.com/remyxai/learning-contract/security/advisories/new)
or by contacting the maintainers directly. Do not open public issues
for vulnerabilities.

## Considerations for integrators

If you embed Learning Contract in a tool that executes code, dispatches
agents, or transmits data over a network, the security boundary is in
your tool, not in this library. See the
[Investigate tool's security model](https://github.com/remyxai/investigate/blob/main/SECURITY.md)
for an example of how to handle evidence provenance, prompt injection,
and secret leakage in an execution context.

# Contributing to Learning Contract

## Running tests

```bash
pip install -e ".[test]"
pytest tests/ -q
```

The test suite validates the reference implementation against the
conformance fixtures, checks referential and temporal integrity, and
exercises the JSON Schemas with an independent validator.

## Contributing to the specification

The specification is in [SPECIFICATION.md](SPECIFICATION.md). Changes
require:

1. A conformance fixture in `schemas/v0.1/fixtures.json` demonstrating
   the new or changed behavior (both positive and negative cases).
2. A corresponding JSON Schema update in `schemas/v0.1/` if the record
   structure changes.
3. A reference implementation update in `src/learning_contract/` that
   passes all existing and new fixtures.

Open an issue describing the proposed change before submitting a PR.

## Reporting issues

- **Bugs**: open an issue with a minimal reproducing example.
- **Security**: report via
  [private advisory](https://github.com/remyxai/learning-contract/security/advisories/new).

## Code style

- Python: stdlib-only runtime (no dependencies in the main package).
- Tests may use `pytest` and `jsonschema` (test extras).
- Keep record examples self-contained and synthetic.

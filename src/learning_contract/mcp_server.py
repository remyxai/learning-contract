#!/usr/bin/env python3
"""Standalone read-only MCP server for Learning Contract stores.

Exposes the six StoreAccessor operations as MCP tools:
  lc_resolve, lc_dependents, lc_support, lc_filter, lc_validate, lc_impact

Requires: learning-contract[mcp] (pip install learning-contract[mcp])

Usage:
    python -m learning_contract.mcp_server /path/to/store1 [/path/to/store2 ...]

Configuration for claude.json / .claude.json::

    {
        "mcpServers": {
            "learning-contract": {
                "type": "stdio",
                "command": "python",
                "args": ["-m", "learning_contract.mcp_server", "/path/to/store"]
            }
        }
    }

Does not require Investigate. Does not write to stores. Does not make
model calls or network requests.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .access import StoreAccessor, ConflictError

# Response-size bounds.
DEFAULT_MAX_RESPONSE_SIZE = 512_000  # ~500KB
MIN_RESPONSE_SIZE = 1024  # enough for any error diagnostic


def _serialize(obj):
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"not serializable: {type(obj)}")


def _validate_store_roots(directories: list[Path]) -> list[Path]:
    """Resolve store paths and reject symlinks escaping their parent.
    Also validates individual JSONL files against the store root."""
    validated = []
    for d in directories:
        d = Path(d)
        resolved = d.resolve()
        if not resolved.is_dir():
            raise ValueError(f"not a directory: {d}")
        if d.is_symlink():
            parent = d.parent.resolve()
            if not resolved.is_relative_to(parent):
                raise ValueError(
                    f"symlink escape: {d} resolves to {resolved}, "
                    f"outside {parent}")
        for f in resolved.iterdir():
            if f.is_symlink():
                f_resolved = f.resolve()
                if not f_resolved.is_relative_to(resolved):
                    raise ValueError(
                        f"symlink escape: {f.name} in {d} resolves to "
                        f"{f_resolved}, outside {resolved}")
        validated.append(resolved)
    return validated


def _bounded_json(result, max_size: int) -> str:
    """Serialize to bounded JSON. Returns a valid diagnostic if oversized."""
    text = json.dumps(result, indent=2, default=_serialize)
    if len(text) <= max_size:
        return text
    return json.dumps({
        "error": "response_too_large",
        "original_size": len(text),
        "max_size": max_size,
        "hint": "Use more specific criteria to reduce result size",
    })


def _dispatch(acc: StoreAccessor, name: str, args: dict):
    """Route an MCP tool call to the appropriate StoreAccessor method."""
    if name == "lc_resolve":
        result = acc.resolve(
            args["record_id"],
            record_type=args.get("record_type"),
            version=args.get("version"),
        )
        if result is None:
            return {"record": None, "found": False}
        return {"record": result, "found": True}
    elif name == "lc_dependents":
        return {"dependents": acc.dependents(args["record_id"])}
    elif name == "lc_support":
        return acc.support(args["claim_id"])
    elif name == "lc_filter":
        criteria = args.get("criteria", {})
        return {"records": acc.filter(
            args["record_type"],
            include_superseded=args.get("include_superseded", False),
            **criteria,
        )}
    elif name == "lc_validate":
        issues = acc.validate()
        errors = [i for i in issues if i["severity"] == "error"]
        warnings = [i for i in issues if i["severity"] == "warning"]
        return {"errors": errors, "warnings": warnings,
                "total_issues": len(issues)}
    elif name == "lc_impact":
        return acc.impact(args["record_id"])
    else:
        raise ValueError(f"unknown tool: {name}")


def create_server(directories: list[Path], *,
                  max_response_size: int = DEFAULT_MAX_RESPONSE_SIZE):
    """Create an MCP server wrapping a StoreAccessor.

    Uses FastMCP for stable cross-version compatibility.
    Requires the ``mcp`` package (optional dependency).
    """
    if max_response_size < MIN_RESPONSE_SIZE:
        raise ValueError(
            f"max_response_size must be >= {MIN_RESPONSE_SIZE}, "
            f"got {max_response_size}")

    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise ImportError(
            "MCP adapter requires the 'mcp' package: "
            "pip install learning-contract[mcp]")

    validated_dirs = _validate_store_roots(directories)
    accessor = StoreAccessor(*validated_dirs)
    mcp = FastMCP("learning-contract")

    @mcp.tool()
    def lc_resolve(record_id: str, record_type: str = None,
                   version: str = None) -> str:
        """Resolve a record by ID. Returns the record or an error."""
        try:
            result = _dispatch(accessor, "lc_resolve", {
                "record_id": record_id,
                "record_type": record_type,
                "version": version,
            })
            return _bounded_json(result, max_response_size)
        except ConflictError as e:
            raise ValueError(json.dumps(
                {"error": "conflict", "detail": str(e)}))

    @mcp.tool()
    def lc_dependents(record_id: str) -> str:
        """Find all records that reference this ID."""
        result = _dispatch(accessor, "lc_dependents",
                           {"record_id": record_id})
        return _bounded_json(result, max_response_size)

    @mcp.tool()
    def lc_support(claim_id: str) -> str:
        """Traverse a claim's evidentiary basis."""
        result = _dispatch(accessor, "lc_support",
                           {"claim_id": claim_id})
        return _bounded_json(result, max_response_size)

    @mcp.tool()
    def lc_filter(record_type: str, include_superseded: bool = False,
                  criteria: dict = None) -> str:
        """Filter records by type and field values."""
        result = _dispatch(accessor, "lc_filter", {
            "record_type": record_type,
            "include_superseded": include_superseded,
            "criteria": criteria or {},
        })
        return _bounded_json(result, max_response_size)

    @mcp.tool()
    def lc_validate() -> str:
        """Structural integrity check across all stores."""
        result = _dispatch(accessor, "lc_validate", {})
        return _bounded_json(result, max_response_size)

    @mcp.tool()
    def lc_impact(record_id: str) -> str:
        """Identify records potentially affected when a record changes."""
        try:
            result = _dispatch(accessor, "lc_impact",
                               {"record_id": record_id})
            return _bounded_json(result, max_response_size)
        except ConflictError as e:
            raise ValueError(json.dumps(
                {"error": "conflict", "detail": str(e)}))

    return mcp


def main():
    """CLI entry point: run the MCP server over stdio."""
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        sys.exit(0)

    max_size = DEFAULT_MAX_RESPONSE_SIZE
    args = []
    i = 1
    while i < len(sys.argv):
        if sys.argv[i] == "--max-response-size" and i + 1 < len(sys.argv):
            max_size = int(sys.argv[i + 1])
            i += 2
        elif not sys.argv[i].startswith("-"):
            args.append(sys.argv[i])
            i += 1
        else:
            i += 1

    dirs = [Path(a) for a in args]
    if not dirs:
        print("Usage: python -m learning_contract.mcp_server "
              "/path/to/store [...]", file=sys.stderr)
        sys.exit(1)

    for d in dirs:
        if not d.is_dir():
            print(f"Not a directory: {d}", file=sys.stderr)
            sys.exit(1)

    server = create_server(dirs, max_response_size=max_size)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Standalone read-only MCP server for Learning Contract stores.

Exposes the six StoreAccessor operations as MCP tools:
  lc_resolve, lc_dependents, lc_support, lc_filter, lc_validate, lc_impact

Requires: learning-contract[mcp] (pip install learning-contract[mcp])

Usage:
    python -m learning_contract.mcp_server /path/to/store1 [/path/to/store2 ...]

Configuration for claude.json / .claude.json:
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

# Maximum response size in characters. Responses exceeding this are
# truncated with a diagnostic.  Configurable via --max-response-size.
DEFAULT_MAX_RESPONSE_SIZE = 512_000  # ~500KB


def _serialize(obj):
    """JSON-safe serialization for MCP tool results."""
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"not serializable: {type(obj)}")


def _validate_store_roots(directories: list[Path]) -> list[Path]:
    """Resolve store paths and reject symlinks escaping their parent.
    Also validates that individual JSONL files don't escape the store root."""
    validated = []
    for d in directories:
        d = Path(d)
        resolved = d.resolve()
        if not resolved.is_dir():
            raise ValueError(f"not a directory: {d}")
        # Reject directory-level symlink escape.
        if d.is_symlink():
            parent = d.parent.resolve()
            if not resolved.is_relative_to(parent):
                raise ValueError(
                    f"symlink escape: {d} resolves to {resolved}, "
                    f"outside {parent}")
        # Check individual JSONL files within the store.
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
    """Serialize result to bounded JSON.  If the full serialization
    exceeds max_size, return a valid JSON diagnostic instead of
    truncated JSON."""
    text = json.dumps(result, indent=2, default=_serialize)
    if len(text) <= max_size:
        return text
    # Return a valid, bounded diagnostic — not truncated JSON.
    return json.dumps({
        "error": "response_too_large",
        "original_size": len(text),
        "max_size": max_size,
        "hint": "Use more specific criteria to reduce result size",
    })


def create_server(directories: list[Path], *,
                  max_response_size: int = DEFAULT_MAX_RESPONSE_SIZE
                  ) -> "Server":
    """Create an MCP server wrapping a StoreAccessor.

    Requires the ``mcp`` package (optional dependency).
    """
    if max_response_size <= 0:
        raise ValueError(
            f"max_response_size must be positive, got {max_response_size}")

    try:
        from mcp.server import Server
        from mcp.types import Tool, TextContent, CallToolResult
    except ImportError:
        raise ImportError(
            "MCP adapter requires the 'mcp' package: "
            "pip install learning-contract[mcp]")

    validated_dirs = _validate_store_roots(directories)
    accessor = StoreAccessor(*validated_dirs)
    server = Server("learning-contract")

    @server.list_tools()
    async def list_tools():
        return [
            Tool(
                name="lc_resolve",
                description=(
                    "Resolve a record by ID. Returns the record or an "
                    "error. Raises on ambiguous records."),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "record_id": {"type": "string"},
                        "record_type": {"type": "string"},
                        "version": {"type": "string"},
                    },
                    "required": ["record_id"],
                },
            ),
            Tool(
                name="lc_dependents",
                description=(
                    "Find all records that reference this ID. "
                    "Excludes ambiguous sources."),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "record_id": {"type": "string"},
                    },
                    "required": ["record_id"],
                },
            ),
            Tool(
                name="lc_support",
                description=(
                    "Traverse a claim's evidentiary basis: "
                    "claim → observations → interventions → evidence. "
                    "Only follows explicitly recorded references."),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "claim_id": {"type": "string"},
                    },
                    "required": ["claim_id"],
                },
            ),
            Tool(
                name="lc_filter",
                description=(
                    "Filter records by type and field values. "
                    "Excludes superseded and ambiguous records by default."),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "record_type": {"type": "string"},
                        "include_superseded": {
                            "type": "boolean", "default": False},
                        "criteria": {
                            "type": "object",
                            "description": (
                                "Field criteria: exact match, "
                                "field__contains, field__in, field__not"),
                        },
                    },
                    "required": ["record_type"],
                },
            ),
            Tool(
                name="lc_validate",
                description=(
                    "Structural integrity check across all stores. "
                    "Reports errors (broken refs, schema violations) "
                    "and warnings (provenance differences). "
                    "Does NOT assess semantic adequacy."),
                inputSchema={
                    "type": "object",
                    "properties": {},
                },
            ),
            Tool(
                name="lc_impact",
                description=(
                    "Identify records potentially affected when a "
                    "record changes. Reports direct/transitive "
                    "dependents, remaining support, affected decisions, "
                    "and completeness. Does NOT determine invalidation."),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "record_id": {"type": "string"},
                    },
                    "required": ["record_id"],
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        try:
            result = _dispatch(accessor, name, arguments)
            text = _bounded_json(result, max_response_size)
            return [TextContent(type="text", text=text)]
        except ConflictError as e:
            error_text = json.dumps(
                {"error": "conflict", "detail": str(e)})
            raise Exception(error_text)
        except Exception as e:
            error_text = json.dumps(
                {"error": type(e).__name__, "detail": str(e)})
            raise Exception(error_text)

    return server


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
        return {
            "errors": errors,
            "warnings": warnings,
            "total_issues": len(issues),
        }

    elif name == "lc_impact":
        return acc.impact(args["record_id"])

    else:
        raise ValueError(f"unknown tool: {name}")


def main():
    """CLI entry point: run the MCP server over stdio."""
    import asyncio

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

    try:
        from mcp.server.stdio import stdio_server
    except ImportError:
        print("MCP adapter requires: pip install learning-contract[mcp]",
              file=sys.stderr)
        sys.exit(1)

    server = create_server(dirs, max_response_size=max_size)

    async def run():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(run())


if __name__ == "__main__":
    main()

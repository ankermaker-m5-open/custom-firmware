#!/usr/bin/env python3
"""Validate api/jsonrpc.schema.json and api/openapi.yaml.

Checks:
  1. JSON Schema Draft 2020-12 structural validity
  2. All $refs resolve
  3. OpenAPI 3.1 structural validity (if validator installed)

Run from repo root. Exits non-zero on any failure.
"""
from __future__ import annotations
import json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent

def load_json(p: Path):
    with p.open() as f: return json.load(f)

def load_yaml(p: Path):
    import yaml
    with p.open() as f: return yaml.safe_load(f)

def walk_refs(obj, path="#"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            new = f"{path}/{k}"
            if k == "$ref" and isinstance(v, str):
                yield (new, v)
            yield from walk_refs(v, new)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_refs(v, f"{path}/{i}")

def resolve_ref(ref: str, root) -> object | None:
    if not ref.startswith("#/"): return object()   # external — skip
    cur = root
    for part in ref[2:].split("/"):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur

def main() -> int:
    failures = 0

    # --- jsonrpc.schema.json ---
    jsonrpc_path = HERE / "api" / "jsonrpc.schema.json"
    print(f"Validating {jsonrpc_path.relative_to(HERE)}")
    schema = load_json(jsonrpc_path)

    try:
        import jsonschema
        jsonschema.Draft202012Validator.check_schema(schema)
        print("  structural: OK (Draft 2020-12)")
    except ImportError:
        print("  structural: SKIPPED (jsonschema not installed)")
    except Exception as e:
        print(f"  structural: FAIL - {e}")
        failures += 1

    refs = list(walk_refs(schema))
    broken = [(p, r) for (p, r) in refs if resolve_ref(r, schema) is None]
    if broken:
        for p, r in broken: print(f"  broken ref: {r} at {p}")
        failures += len(broken)
    else:
        print(f"  refs: OK ({len(refs)} resolved)")

    # --- openapi.yaml ---
    openapi_path = HERE / "api" / "openapi.yaml"
    print(f"Validating {openapi_path.relative_to(HERE)}")
    try:
        spec = load_yaml(openapi_path)
        print("  yaml parse: OK")
    except Exception as e:
        print(f"  yaml parse: FAIL - {e}")
        return 1

    try:
        from openapi_spec_validator import validate_spec
        validate_spec(spec)
        print("  OpenAPI 3.1: OK")
    except ImportError:
        print("  OpenAPI 3.1: SKIPPED (openapi-spec-validator not installed)")
    except Exception as e:
        print(f"  OpenAPI 3.1: FAIL - {e}")
        failures += 1

    refs = list(walk_refs(spec))
    broken = [(p, r) for (p, r) in refs if r.startswith("#/") and resolve_ref(r, spec) is None]
    if broken:
        for p, r in broken: print(f"  broken ref: {r} at {p}")
        failures += len(broken)
    else:
        print(f"  refs: OK ({len(refs)} resolved)")

    print()
    if failures:
        print(f"FAIL ({failures} issues)")
        return 1
    print("OK")
    return 0

if __name__ == "__main__":
    sys.exit(main())

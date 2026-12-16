"""Shared API & task contract validator and breaking-change detector (F6)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CONTRACTS_DIR = Path(__file__).resolve().parent
DEFAULT_TASK_SCHEMA_PATH = CONTRACTS_DIR / "task_contract.schema.json"


def load_task_contract(schema_path: Path | None = None) -> dict[str, Any]:
    path = schema_path or DEFAULT_TASK_SCHEMA_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def _check_type(value: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    return True


def validate_contract_instance(
    payload: Any,
    definition_name: str,
    schema: dict[str, Any] | None = None,
    path: str = "$",
) -> list[str]:
    """Validate a Python payload against a named definition in `task_contract.schema.json`."""
    doc = schema or load_task_contract()
    definitions = doc.get("definitions") or {}
    defn = definitions.get(definition_name)
    if not isinstance(defn, dict):
        return [f"{path}: unknown contract definition '{definition_name}'"]

    if not isinstance(payload, dict):
        return [f"{path}: expected object for {definition_name}, got {type(payload).__name__}"]

    errors: list[str] = []
    fields = defn.get("fields") or {}
    for fname, spec in fields.items():
        if not isinstance(spec, dict):
            continue
        fpath = f"{path}.{fname}"
        if fname not in payload:
            if spec.get("required"):
                errors.append(f"{fpath}: missing required field")
            continue

        val = payload[fname]
        if val is None:
            if spec.get("nullable"):
                continue
            if spec.get("required"):
                errors.append(f"{fpath}: null is not allowed for required non-nullable field")
            continue

        expected_type = str(spec.get("type") or "")
        if expected_type and not _check_type(val, expected_type):
            errors.append(f"{fpath}: expected {expected_type}, got {type(val).__name__}")
            continue

        enum_vals = spec.get("enum")
        if isinstance(enum_vals, list) and val not in enum_vals:
            errors.append(f"{fpath}: value {val!r} not in allowed enum {enum_vals}")

        if expected_type in ("integer", "number"):
            if "minimum" in spec and val < spec["minimum"]:
                errors.append(f"{fpath}: value {val} < minimum {spec['minimum']}")
            if "maximum" in spec and val > spec["maximum"]:
                errors.append(f"{fpath}: value {val} > maximum {spec['maximum']}")

        ref = spec.get("ref")
        if isinstance(ref, str) and ref:
            errors.extend(validate_contract_instance(val, ref, schema=doc, path=fpath))

    return errors


def detect_breaking_contract_changes(old_schema: dict[str, Any], new_schema: dict[str, Any]) -> list[str]:
    """Detect breaking schema/contract changes between baseline and candidate contract docs."""
    issues: list[str] = []

    old_sse = old_schema.get("sse") or {}
    new_sse = new_schema.get("sse") or {}
    old_terms = set(old_sse.get("terminal_statuses") or [])
    new_terms = set(new_sse.get("terminal_statuses") or [])
    removed_terms = sorted(old_terms - new_terms)
    if removed_terms:
        issues.append(f"sse.terminal_statuses: removed terminal status(es) {removed_terms}")

    old_errs = set((old_schema.get("http_errors") or {}).keys())
    new_errs = set((new_schema.get("http_errors") or {}).keys())
    removed_errs = sorted(old_errs - new_errs)
    if removed_errs:
        issues.append(f"http_errors: removed documented HTTP error code(s) {removed_errs}")

    old_defs = old_schema.get("definitions") or {}
    new_defs = new_schema.get("definitions") or {}
    for dname, old_def in old_defs.items():
        if dname not in new_defs:
            issues.append(f"definitions.{dname}: removed contract definition")
            continue
        new_def = new_defs[dname] or {}
        old_fields = (old_def or {}).get("fields") or {}
        new_fields = new_def.get("fields") or {}
        for fname in new_fields.keys() - old_fields.keys():
            if new_fields[fname].get('required'):
                issues.append(f'definitions.{dname}.{fname}: added required field')
        for fname, old_spec in old_fields.items():
            if fname not in new_fields:
                issues.append(f"definitions.{dname}.{fname}: removed or renamed field")
                continue
            new_spec = new_fields[fname] or {}
            if old_spec.get("type") != new_spec.get("type"):
                issues.append(
                    f"definitions.{dname}.{fname}: type changed from {old_spec.get('type')!r} to {new_spec.get('type')!r}"
                )
            if not old_spec.get("required") and new_spec.get("required"):
                issues.append(f"definitions.{dname}.{fname}: optional field became required")
            if old_spec.get("nullable") and not new_spec.get("nullable"):
                issues.append(f"definitions.{dname}.{fname}: nullable field became non-nullable")
            if old_spec.get('ref') != new_spec.get('ref'):
                issues.append(f'definitions.{dname}.{fname}: reference changed')
            if (new_spec.get('minimum', float('-inf')) > old_spec.get('minimum', float('-inf'))
                    or new_spec.get('maximum', float('inf')) < old_spec.get('maximum', float('inf'))):
                issues.append(f'definitions.{dname}.{fname}: narrowed numeric range')
            old_enum = old_spec.get("enum")
            new_enum = new_spec.get("enum")
            if old_enum is None and isinstance(new_enum, list):
                issues.append(f'definitions.{dname}.{fname}: added enum constraint')
            if isinstance(old_enum, list):
                if not isinstance(new_enum, list):
                    issues.append(f"definitions.{dname}.{fname}: enum constraint changed incompatibly")
                else:
                    dropped = [v for v in old_enum if v not in new_enum]
                    if dropped:
                        issues.append(f"definitions.{dname}.{fname}: removed allowed enum value(s) {dropped}")

    return issues

#!/usr/bin/env python3
"""Finalize and structurally validate a case result against its original output contract."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from workflow import contract_fields, read_json, write_json


def empty(value) -> bool:
    return value is None or value == ""


def schema_validation(value, schema, path="$") -> list[str]:
    """Validate the JSON-Schema subset used by case contracts without extra packages."""
    if not isinstance(schema, dict):
        return []
    errors = []
    allowed_types = schema.get("type")
    if allowed_types:
        types = allowed_types if isinstance(allowed_types, list) else [allowed_types]
        matches = []
        for kind in types:
            matches.append({
                "object": isinstance(value, dict),
                "array": isinstance(value, list),
                "string": isinstance(value, str),
                "number": isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
                "integer": (isinstance(value, int) and not isinstance(value, bool)) or (isinstance(value, float) and math.isfinite(value) and value.is_integer()),
                "boolean": isinstance(value, bool),
                "null": value is None,
            }.get(kind, False))
        if not any(matches):
            return [f"{path}: expected JSON type {types}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value is not in the declared enum")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"{path}: missing required property {name}")
        for name, child_schema in schema.get("properties", {}).items():
            if name in value:
                errors.extend(schema_validation(value[name], child_schema, f"{path}.{name}"))
    if isinstance(value, list):
        if schema.get("minItems") is not None and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than minItems={schema['minItems']}")
        if schema.get("items") is not None:
            for index, item in enumerate(value):
                errors.extend(schema_validation(item, schema["items"], f"{path}[{index}]"))
    if isinstance(value, str) and schema.get("minLength") is not None and len(value) < schema["minLength"]:
        errors.append(f"{path}: shorter than minLength={schema['minLength']}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--result", required=True, help="case-specific result JSON completed by the analyst/agent")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--strict", action="store_true", help="return exit code 2 when required fields or artifacts are unresolved")
    args = parser.parse_args()
    case_path = Path(args.case).resolve()
    result_path = Path(args.result).resolve()
    output_dir = Path(args.output).resolve()
    case = read_json(case_path) if case_path.is_file() else {}
    result = read_json(result_path)
    if not isinstance(result, dict):
        raise ValueError("result JSON must be an object")
    expected_case_id = str(case.get("case_id") or case.get("id") or result.get("case_id") or "unknown_case")
    errors = []
    warnings = []
    if not case:
        errors.append("case.json was not found or was empty; status must remain partial")
    if str(result.get("case_id")) != expected_case_id:
        errors.append(f"case_id mismatch: expected {expected_case_id!r}, got {result.get('case_id')!r}")
    else:
        result["case_id"] = expected_case_id
    fields = contract_fields(case)
    for field in fields:
        name = field["name"]
        if name not in result:
            if field.get("required", True):
                errors.append(f"missing required output_contract field: {name}")
        elif field.get("required", True) and empty(result[name]):
            errors.append(f"empty required output_contract field: {name}")
    contract = case.get("output_contract", {})
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        errors.extend(schema_validation(result, contract))
    for base_field in ["status", "main_results", "sources", "uncertainty", "change_records"]:
        if base_field not in result:
            errors.append(f"missing base evidence field: {base_field}")
    if result.get("status") not in {"complete", "partial", "failed"}:
        errors.append("status must be one of complete, partial, failed")
    artifacts = result.get("artifacts", {})
    if isinstance(artifacts, dict):
        for label, value in artifacts.items():
            paths = value if isinstance(value, list) else [value]
            for item in paths:
                if isinstance(item, str) and not re.match(r"^[a-z]+://", item):
                    candidate = output_dir / item
                    if not candidate.exists():
                        errors.append(f"artifact does not exist: {label} -> {item}")
    main_items = result.get("main_results") if isinstance(result.get("main_results"), list) else []
    query_items = result.get("queries") if isinstance(result.get("queries"), list) else []
    if result.get("status") == "complete" and any(item.get("status") not in {"ok", "complete", None} for item in main_items if isinstance(item, dict)):
        errors.append("complete status conflicts with a failed main_results item")
    if result.get("status") == "complete" and any(item.get("status") not in {"ok", "complete", None} for item in query_items if isinstance(item, dict)):
        errors.append("complete status conflicts with a failed queries item")
    serialized = json.dumps(result, ensure_ascii=False)
    if re.search(r"asp_[A-Za-z0-9]{16,}", serialized) or "PLAYGROUND_TOKEN" in serialized:
        errors.append("possible credential found in result.json")
    analysis_path = output_dir / "analysis_results.json"
    if analysis_path.is_file() and "main_results" in result:
        saved = read_json(analysis_path)
        if result["main_results"] != saved:
            errors.append("main_results differs from canonical analysis_results.json; update the canonical analysis through a documented rerun rather than altering reported numbers")
    query_log_path = output_dir / "evidence" / "query_log.json"
    if query_log_path.is_file():
        if "queries" not in result:
            errors.append("queries field is required when canonical evidence/query_log.json exists")
        else:
            saved_queries = read_json(query_log_path)
            if result["queries"] != saved_queries:
                errors.append("queries differs from canonical evidence/query_log.json; rerun or transparently regenerate both records")
    if errors:
        result["status"] = "partial" if case else "failed"
        existing = result.get("uncertainty")
        if not isinstance(existing, list):
            existing = [] if existing is None or existing == "" else [str(existing)]
        message = "Final structural validation unresolved: " + "; ".join(errors)
        if message not in existing:
            existing.append(message)
        result["uncertainty"] = existing
    destination = output_dir / "result.json"
    output_dir.mkdir(parents=True, exist_ok=True)
    if result_path != destination:
        write_json(destination, result)
    else:
        write_json(destination, result)
    report_path = output_dir / "report.md"
    if report_path.is_file():
        report_text = report_path.read_text(encoding="utf-8")
        report_text = re.sub(r"\*\*Run status:\*\* [a-z]+", f"**Run status:** {result['status']}", report_text, count=1)
        report_path.write_text(report_text, encoding="utf-8")
    audit = {"status": "passed" if not errors else "failed", "case_id": expected_case_id, "contract_field_count": len(fields), "errors": errors, "warnings": warnings, "result": str(destination), "semantic_warning": "Structural validation does not prove numerical correctness or appropriate method selection."}
    write_json(output_dir / "evidence" / "final_validation.json", audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if errors and args.strict:
        raise SystemExit(2)


if __name__ == "__main__":
    main()

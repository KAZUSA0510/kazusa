#!/usr/bin/env python3
"""Auditable data cleaning and statistical workflow for delimited, JSON, XLSX and SQLite inputs."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from statcore import categorical_summary, category_label, descriptive, holm, native, run_analysis

SKILL_VERSION = "1.0.0"
DATA_SUFFIXES = {".csv", ".tsv", ".txt", ".data", ".json", ".jsonl", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db"}
DEFAULT_MISSING_TOKENS = ["", "NA", "N/A", "na", "n/a", "NaN", "nan", "NULL", "null"]


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(native(value), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    def reject_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON constant is not allowed: {value}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("_.")
    return cleaned[:100] or "unnamed"


def sqlite_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.execute("PRAGMA query_only=ON")
    return connection


def sqlite_tables(path: Path) -> list[str]:
    with sqlite_connection(path) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
    return [row[0] for row in rows]


def validate_sql(query: str) -> str:
    query = query.strip()
    if not re.match(r"^(SELECT|WITH)\b", query, flags=re.IGNORECASE):
        raise ValueError("only read-only SELECT/WITH queries are allowed")
    if ";" in query.rstrip(";"):
        raise ValueError("multiple SQL statements are not allowed")
    return query.rstrip(";")


def load_delimited(path: Path, raw: bool, source: dict[str, Any]) -> pd.DataFrame:
    delimiter = source.get("delimiter")
    kwargs: dict[str, Any] = {"sep": delimiter or ("\t" if path.suffix.lower() == ".tsv" else ",")}
    if delimiter is None and source.get("column_names") and len(source["column_names"]) > 1:
        kwargs.update(sep=None, engine="python")
    if "header" in source:
        kwargs["header"] = source["header"]
    if source.get("column_names"):
        kwargs["names"] = source["column_names"]
        kwargs["header"] = source.get("header", None)
    elif "header" in source and source["header"] is None:
        raise ValueError("headerless input requires source.column_names so fields are not inferred from data")
    for option in ["skiprows", "encoding"]:
        if source.get(option) is not None:
            kwargs[option] = source[option]
    if raw:
        kwargs.update(dtype=str, keep_default_na=False, na_filter=False)
    try:
        frame = pd.read_csv(path, **kwargs)
        resolved = "Python csv sniffer for headerless named columns" if kwargs["sep"] is None else str(kwargs["sep"])
        # A one-column parse is not proof of a one-column file. Sniff once and retain
        # the alternative only when it yields multiple columns; record this decision.
        if delimiter is None and path.suffix.lower() != ".tsv" and frame.shape[1] == 1:
            alternate_kwargs = {**kwargs, "sep": None, "engine": "python"}
            alternate = pd.read_csv(path, **alternate_kwargs)
            if alternate.shape[1] > 1:
                frame = alternate
                resolved = "Python csv sniffer after one-column comma parse"
    except Exception:
        if delimiter is not None or path.suffix.lower() == ".tsv":
            raise
        kwargs["sep"] = None
        kwargs["engine"] = "python"
        frame = pd.read_csv(path, **kwargs)
        resolved = "Python csv sniffer after parse failure"
    expected = source.get("expected_columns")
    if expected is not None:
        expected_count = len(expected) if isinstance(expected, list) else int(expected)
        if frame.shape[1] != expected_count:
            raise ValueError(f"column-count validation failed: expected {expected_count}, got {frame.shape[1]}")
        if isinstance(expected, list) and list(frame.columns) != expected:
            raise ValueError(f"column names differ from expected schema: expected {expected}, got {list(frame.columns)}")
    if not frame.columns.is_unique:
        raise ValueError("input column names are not unique; disambiguate the schema before analysis")
    frame.attrs["resolved_delimiter"] = resolved
    return frame


def load_table(source: dict[str, Any], input_dir: Path, raw: bool = True) -> tuple[pd.DataFrame, dict[str, Any]]:
    path_value = source.get("path")
    if not path_value:
        raise ValueError("source.path is required after input inspection")
    path = Path(path_value)
    if not path.is_absolute():
        path = input_dir / path
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"input data file not found: {path}")
    suffix = path.suffix.lower()
    provenance: dict[str, Any] = {"path": str(path), "sha256": sha256(path), "loader": None}
    if suffix in {".csv", ".tsv", ".txt", ".data"}:
        frame = load_delimited(path, raw=raw, source=source)
        provenance["loader"] = "pandas.read_csv; raw strings with NA filter disabled" if raw else "pandas.read_csv"
        provenance["delimiter"] = frame.attrs.get("resolved_delimiter")
        provenance["header"] = source.get("header", 0)
        provenance["column_names"] = source.get("column_names")
    elif suffix == ".jsonl":
        frame = pd.read_json(path, lines=True, dtype=not raw)
        provenance["loader"] = "pandas.read_json(lines=True)"
    elif suffix == ".json":
        if source.get("records_key"):
            payload = read_json(path)
            for key in str(source["records_key"]).split("."):
                payload = payload[key]
            frame = pd.DataFrame(payload)
            provenance["records_key"] = source["records_key"]
        else:
            frame = pd.read_json(path, dtype=not raw)
        provenance["loader"] = "pandas.read_json or explicit records_key"
    elif suffix in {".xlsx", ".xls"}:
        frame = pd.read_excel(path, sheet_name=source.get("sheet", 0), dtype=str if raw else None)
        provenance["loader"] = "pandas.read_excel"
        provenance["sheet"] = source.get("sheet", 0)
    elif suffix in {".sqlite", ".sqlite3", ".db"}:
        with sqlite_connection(path) as connection:
            if source.get("sql"):
                query = validate_sql(source["sql"])
                frame = pd.read_sql_query(query, connection)
                provenance["sql"] = query
                provenance["loader"] = "SQLite read-only URI + PRAGMA query_only"
            else:
                table = source.get("table")
                tables = sqlite_tables(path)
                if table is None:
                    if len(tables) != 1:
                        raise ValueError(f"database has {len(tables)} tables/views; specify source.table explicitly: {tables}")
                    table = tables[0]
                if table not in tables:
                    raise ValueError(f"unknown SQLite table/view {table!r}; available: {tables}")
                quoted = str(table).replace('"', '""')
                frame = pd.read_sql_query(f'SELECT * FROM "{quoted}"', connection)
                provenance["table"] = table
                provenance["loader"] = "SQLite read-only full-table SELECT"
    else:
        raise ValueError(f"unsupported data suffix: {suffix}")
    if not frame.columns.is_unique:
        raise ValueError("loaded table has duplicate column names; use an explicit schema/query that disambiguates them")
    provenance["n_rows"] = len(frame)
    provenance["columns"] = list(frame.columns)
    return frame, provenance


def discover_source(input_dir: Path) -> dict[str, Any]:
    candidates = []
    for path in sorted(input_dir.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.suffix.lower() in DATA_SUFFIXES and path.name != "case.json":
            candidates.append(path)
    if len(candidates) != 1:
        raise ValueError(f"source is ambiguous ({len(candidates)} candidate files); specify source.path. Candidates: {[str(path) for path in candidates]}")
    path = candidates[0]
    source: dict[str, Any] = {"path": str(path)}
    if path.suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
        tables = sqlite_tables(path)
        if len(tables) != 1:
            raise ValueError(f"database table is ambiguous; specify source.table from {tables}")
        source["table"] = tables[0]
    return source


def inspect_file(path: Path, source_hint: dict[str, Any] | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path), "suffix": path.suffix.lower()}
    try:
        if path.suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
            tables = []
            with sqlite_connection(path) as connection:
                for table in sqlite_tables(path):
                    quoted = table.replace('"', '""')
                    columns = [dict(zip(["cid", "name", "declared_type", "not_null", "default", "primary_key"], row)) for row in connection.execute(f'PRAGMA table_info("{quoted}")').fetchall()]
                    count = connection.execute(f'SELECT COUNT(*) FROM "{quoted}"').fetchone()[0]
                    tables.append({"table": table, "n_rows": count, "columns": columns})
            record["database"] = {"tables": tables, "access": "read-only; no query executed beyond schema and row counts"}
        elif path.suffix.lower() in DATA_SUFFIXES and path.name != "case.json":
            source = {**(source_hint or {}), "path": str(path)}
            frame, provenance = load_table(source, path.parent, raw=True)
            record["inspection_assumption"] = "source options from the explicit analysis plan" if source_hint else "generic preview using default reader options; an explicit plan may refine header/delimiter/schema"
            record["table"] = {
                "n_rows": len(frame),
                "n_columns": len(frame.columns),
                "columns": [
                    {
                        "name": str(column),
                        "observed_dtype": str(frame[column].dtype),
                        "blank_or_na_count": int(frame[column].isna().sum() + (frame[column].astype(str).str.strip() == "").sum()),
                        "n_distinct_raw": int(frame[column].nunique(dropna=True)),
                        "raw_examples": [native(value) for value in frame[column].drop_duplicates().head(5).tolist()],
                    }
                    for column in frame.columns
                ],
                "loader": provenance["loader"],
            }
    except Exception as exc:
        record["inspection_error"] = f"{type(exc).__name__}: {exc}"
    return native(record)


def inspect_inputs(input_dir: Path, output_dir: Path, work_dir: Path, source_hint: dict[str, Any] | None = None) -> dict[str, Any]:
    if not input_dir.is_dir():
        raise FileNotFoundError(f"input directory not found: {input_dir}")
    evidence_dir = output_dir / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    hint_path = None
    if source_hint and source_hint.get("path"):
        hint_path = Path(source_hint["path"])
        if not hint_path.is_absolute():
            hint_path = input_dir / hint_path
        hint_path = hint_path.resolve()
    files = []
    for path in sorted(input_dir.rglob("*")):
        if path.is_file() and not path.is_symlink():
            files.append(inspect_file(path, source_hint if hint_path == path.resolve() else None))
    inventory = {"input_root": str(input_dir), "n_files": len(files), "files": files}
    write_json(evidence_dir / "input_inventory.json", inventory)
    dictionary_path = evidence_dir / "data_dictionary_review.md"
    if not dictionary_path.exists():
        dictionary_path.write_text(
            "# Data dictionary review\n\n"
            "Complete this from the supplied data dictionary and actual schema before analysis.\n\n"
            "| Field | Role | Meaning | Unit | Valid range | Missing code | Repeated-measure role | Source |\n"
            "|---|---|---|---|---|---|---|---|\n"
            "| _fill from supplied evidence_ | | | | | | | |\n\n"
            "Unknown units or field semantics remain unknown; do not infer them from a dataset label alone.\n",
            encoding="utf-8",
        )
    return inventory


def apply_missing(working: pd.DataFrame, plan: dict[str, Any]) -> dict[str, Any]:
    tokens = plan.get("missing_tokens", DEFAULT_MISSING_TOKENS)
    canonical = {str(token).strip().lower() for token in tokens}
    per_column = {}
    for column in working.columns:
        if column == "__stat_skill_row_id__":
            continue
        series = working[column]
        missing = series.isna()
        if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
            stripped = series.astype(str).str.strip()
            missing = missing | stripped.str.lower().isin(canonical)
        observed_tokens = series[missing].astype(str).value_counts().to_dict()
        per_column[str(column)] = {"n_missing": int(missing.sum()), "raw_missing_tokens": {str(k): int(v) for k, v in observed_tokens.items()}}
        working.loc[missing, column] = pd.NA
    return {"tokens_case_insensitive_after_trim": sorted(canonical), "zero_is_missing": False, "per_column": per_column}


def convert_types(working: pd.DataFrame, plan: dict[str, Any]) -> dict[str, Any]:
    explicit_numeric = list(plan.get("numeric_columns", []))
    categorical = set(plan.get("categorical_columns", []))
    protected = categorical | set(plan.get("id_columns", [])) | set(plan.get("datetime_columns", []))
    group = plan.get("group_column")
    if group:
        protected.add(group)
    for spec in plan.get("analyses", []):
        for key in ["group", "condition", "id", "row", "column"]:
            if spec.get(key):
                protected.add(spec[key])
        protected.update(spec.get("categorical_predictors", []))
    numeric = list(explicit_numeric)
    inference = {}
    for column in working.columns:
        if column == "__stat_skill_row_id__" or column in protected or column in numeric:
            continue
        nonmissing = working[column].dropna()
        if len(nonmissing) == 0:
            continue
        converted = pd.to_numeric(nonmissing, errors="coerce")
        fraction = float(converted.notna().mean())
        inference[str(column)] = {"numeric_parse_fraction": fraction, "threshold": 0.95}
        if fraction >= 0.95:
            numeric.append(column)
    conversions = {}
    for column in numeric:
        if column not in working.columns:
            raise ValueError(f"numeric column absent: {column}")
        before = working[column].copy()
        after = pd.to_numeric(before, errors="coerce")
        invalid = before.notna() & after.isna()
        examples = [
            {"source_row": int(working.loc[index, "__stat_skill_row_id__"]), "raw_value": str(before.loc[index])}
            for index in working.index[invalid][:20]
        ]
        infinite = pd.Series(np.isinf(after.to_numpy(dtype=float, na_value=np.nan)), index=working.index)
        infinite_examples = [{"source_row": int(working.loc[index, "__stat_skill_row_id__"]), "raw_value": str(before.loc[index])} for index in working.index[infinite][:20]]
        after.loc[infinite] = pd.NA
        working[column] = after
        conversions[str(column)] = {"target": "numeric", "n_invalid_coerced_to_missing": int(invalid.sum()), "n_infinite_set_to_missing": int(infinite.sum()), "invalid_examples": examples, "infinite_examples": infinite_examples, "explicit": column in explicit_numeric}
    for column in plan.get("datetime_columns", []):
        before = working[column].copy()
        after = pd.to_datetime(before, errors="coerce")
        invalid = before.notna() & after.isna()
        working[column] = after
        conversions[str(column)] = {"target": "datetime", "n_invalid_coerced_to_missing": int(invalid.sum()), "invalid_rows": [int(value) for value in working.loc[invalid, "__stat_skill_row_id__"].head(20)]}
    return {"numeric_columns": numeric, "inference": inference, "conversions": conversions, "protected_columns": sorted(protected)}


def filter_rows(working: pd.DataFrame, filters: list[dict[str, Any]]) -> pd.Series:
    keep = pd.Series(True, index=working.index)
    operators = {
        "==": lambda series, value: series == value,
        "!=": lambda series, value: series != value,
        ">": lambda series, value: series > value,
        ">=": lambda series, value: series >= value,
        "<": lambda series, value: series < value,
        "<=": lambda series, value: series <= value,
        "in": lambda series, value: series.isin(value),
        "notna": lambda series, value: series.notna(),
        "isna": lambda series, value: series.isna(),
    }
    for rule in filters:
        column, operator = rule["column"], rule["operator"]
        if column not in working or operator not in operators:
            raise ValueError(f"invalid filter: {rule}")
        keep &= operators[operator](working[column], rule.get("value")).fillna(False)
    return keep


def detect_outliers(working: pd.DataFrame, active: pd.Series, columns: list[str]) -> tuple[pd.DataFrame, dict[str, Any]]:
    records = []
    methods: dict[str, Any] = {}
    for column in columns:
        values = pd.to_numeric(working.loc[active, column], errors="coerce")
        finite = values[np.isfinite(values)]
        if len(finite) < 4:
            methods[str(column)] = {"status": "not_assessed", "reason": "fewer than four finite values"}
            continue
        q1, median, q3 = np.quantile(finite, [0.25, 0.5, 0.75])
        iqr = q3 - q1
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        mad = float(np.median(np.abs(finite - median)))
        iqr_flag = pd.Series(False, index=values.index)
        robust_flag = pd.Series(False, index=values.index)
        if iqr > 0:
            iqr_flag = (values < lower) | (values > upper)
        if mad > 0:
            robust_z = 0.6745 * (values - median) / mad
            robust_flag = robust_z.abs() > 3.5
        methods[str(column)] = {
            "status": "ok",
            "n": len(finite),
            "iqr": {"q1": q1, "q3": q3, "lower_fence": lower, "upper_fence": upper, "n_flagged": int(iqr_flag.sum())},
            "modified_z": {"median": median, "mad": mad, "threshold": 3.5, "n_flagged": int(robust_flag.sum())},
        }
        flagged = iqr_flag | robust_flag
        for index in values.index[flagged]:
            records.append(
                {
                    "source_row": int(working.loc[index, "__stat_skill_row_id__"]),
                    "column": str(column),
                    "value": native(working.loc[index, column]),
                    "iqr_flag": bool(iqr_flag.loc[index]),
                    "modified_z_flag": bool(robust_flag.loc[index]),
                    "interpretation": "screening flag, not proof of error",
                }
            )
    return pd.DataFrame(records), native(methods)


def clean_data(raw: pd.DataFrame, plan: dict[str, Any], output_dir: Path) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any]]:
    evidence = output_dir / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    if "__stat_skill_row_id__" in raw.columns:
        raise ValueError("input uses the reserved internal column __stat_skill_row_id__; rename it explicitly in a documented staging query")
    lineage_column = "input_source_row"
    while lineage_column in raw.columns:
        lineage_column = "stat_skill_" + lineage_column
    raw_snapshot = raw.copy()
    raw_snapshot.insert(0, lineage_column, np.arange(1, len(raw_snapshot) + 1))
    raw_snapshot.to_csv(evidence / "raw_selected_table.csv", index=False)
    working = raw.copy()
    working.insert(0, "__stat_skill_row_id__", np.arange(1, len(working) + 1))
    missing = apply_missing(working, plan)
    conversions = convert_types(working, plan)
    active = pd.Series(True, index=working.index)
    reasons: dict[Any, list[str]] = {index: [] for index in working.index}
    row_flow = [{"step": "raw", "n_active": int(active.sum())}]

    def exclude(mask: pd.Series, reason: str, step: str) -> None:
        nonlocal active
        mask = mask.reindex(working.index).fillna(False).astype(bool) & active
        for index in working.index[mask]:
            reasons[index].append(reason)
        active = active & ~mask
        row_flow.append({"step": step, "n_newly_excluded": int(mask.sum()), "n_active": int(active.sum())})

    filters = plan.get("filters", [])
    if filters:
        keep = filter_rows(working, filters)
        exclude(~keep, "does_not_meet_explicit_inclusion_filter", "inclusion_filters")
    duplicate_policy = plan.get("duplicate_policy", "report")
    original_columns = [column for column in working.columns if column != "__stat_skill_row_id__"]
    duplicate_mask_all = working.duplicated(original_columns, keep=False)
    duplicate_groups = working.loc[duplicate_mask_all, ["__stat_skill_row_id__"] + original_columns]
    duplicate_groups.to_csv(evidence / "duplicate_records.csv", index=False)
    key = plan.get("duplicate_key", [])
    key_duplicate_count = int(working.duplicated(key, keep=False).sum()) if key else None
    if duplicate_policy == "drop_exact":
        exclude(working.duplicated(original_columns, keep="first"), "exact_duplicate_keep_first", "exact_duplicates")
    elif duplicate_policy in {"drop_key", "drop_key_first"}:
        if not key:
            raise ValueError("drop_key requires duplicate_key")
        exclude(working.duplicated(key, keep="first"), "duplicate_key_keep_first", "key_duplicates")
    elif duplicate_policy != "report":
        raise ValueError("duplicate_policy must be report, drop_exact, or drop_key")
    duplicate_info = {
        "policy": duplicate_policy,
        "n_rows_in_exact_duplicate_groups_before_removal": int(duplicate_mask_all.sum()),
        "n_exact_duplicate_rows_after_first_occurrence": int(working.duplicated(original_columns).sum()),
        "duplicate_key": key,
        "n_rows_in_key_duplicate_groups": key_duplicate_count,
        "note": "Exact repeated measurements can be legitimate. Removal occurs only under an explicit plan and is never based on outcome alone.",
    }

    range_changes = []
    for rule in plan.get("range_rules", []):
        column = rule["column"]
        values = pd.to_numeric(working[column], errors="coerce")
        invalid = pd.Series(False, index=working.index)
        if rule.get("min") is not None:
            invalid |= values < rule["min"]
        if rule.get("max") is not None:
            invalid |= values > rule["max"]
        invalid &= active & values.notna()
        action = rule.get("action", "report")
        for index in working.index[invalid]:
            range_changes.append({"source_row": int(working.loc[index, "__stat_skill_row_id__"]), "column": column, "value": native(working.loc[index, column]), "min": rule.get("min"), "max": rule.get("max"), "action": action, "basis": rule.get("basis", "user-supplied range rule")})
        if action == "exclude":
            exclude(invalid, f"outside_valid_range:{column}", f"range:{column}")
        elif action == "missing":
            working.loc[invalid, column] = pd.NA
        elif action != "report":
            raise ValueError(f"unsupported range action: {action}")
    row_flow.append({"step": "range_checks_complete", "n_active": int(active.sum())})

    numeric_columns = conversions["numeric_columns"]
    outlier_columns = plan.get("outlier_columns", numeric_columns)
    outliers, outlier_methods = detect_outliers(working, active, outlier_columns)
    outliers.to_csv(evidence / "outlier_flags.csv", index=False)
    outlier_policy = plan.get("outlier_policy", "report")
    if outlier_policy == "exclude":
        if outliers.empty:
            exclusion_mask = pd.Series(False, index=working.index)
        else:
            allowed_methods = set(plan.get("outlier_methods", ["iqr"]))
            selected = outliers[[bool(row["iqr_flag"] and "iqr" in allowed_methods or row["modified_z_flag"] and "modified_z" in allowed_methods) for _, row in outliers.iterrows()]]
            rows_to_exclude = set(selected["source_row"].astype(int))
            exclusion_mask = working["__stat_skill_row_id__"].isin(rows_to_exclude)
        exclude(exclusion_mask, "statistical_outlier_explicitly_excluded", "outlier_exclusion")
    elif outlier_policy != "report":
        raise ValueError("outlier_policy must be report or exclude")

    excluded = working.loc[~active].copy()
    excluded["exclusion_reason"] = [";".join(reasons[index]) for index in excluded.index]
    excluded.to_csv(evidence / "excluded_rows.csv", index=False)
    cleaned = working.loc[active].copy().rename(columns={"__stat_skill_row_id__": lineage_column})
    cleaned.to_csv(output_dir / "cleaned.csv", index=False)
    lineage = cleaned[[lineage_column]].copy()
    lineage["included"] = True
    lineage.to_csv(evidence / "row_lineage.csv", index=False)
    missing_after = {str(column): int(cleaned[column].isna().sum()) for column in cleaned.columns}
    log = {
        "row_flow": row_flow,
        "n_raw": len(raw),
        "n_cleaned": len(cleaned),
        "n_excluded": len(raw) - len(cleaned),
        "missing_before": missing,
        "missing_after": missing_after,
        "type_conversion": conversions,
        "filters": filters,
        "duplicates": duplicate_info,
        "range_changes": range_changes,
        "outliers": {"policy": outlier_policy, "columns": outlier_columns, "methods": outlier_methods, "n_flagged_cells": len(outliers)},
    }
    write_json(evidence / "cleaning_log.json", log)
    return cleaned, log, {"numeric_columns": numeric_columns, "categorical_columns": list(plan.get("categorical_columns", []))}


def grouped_descriptives(cleaned: pd.DataFrame, columns: list[str], group: str, level: float) -> dict[str, Any]:
    result = {}
    for label, subset in cleaned.groupby(group, dropna=False, sort=True):
        result[str(label)] = {column: descriptive(subset[column], level) for column in columns}
    return result


def grouped_outcomes(cleaned: pd.DataFrame, outcome: str, grouping: str, labels: list[str]) -> list[pd.Series]:
    """Select plotting groups with exactly the same label normalization as inference."""
    normalized = cleaned[grouping].map(category_label)
    return [pd.to_numeric(cleaned.loc[normalized == str(label), outcome], errors="coerce").dropna() for label in labels]


def make_figures(cleaned: pd.DataFrame, numeric_columns: list[str], categorical_columns: list[str], group: str | None, output_dir: Path, results: list[dict[str, Any]]) -> list[dict[str, str]]:
    figure_dir = output_dir / "figures"
    figure_dir.mkdir(parents=True, exist_ok=True)
    figures = []
    missing = cleaned[numeric_columns + categorical_columns].isna().mean() if numeric_columns + categorical_columns else pd.Series(dtype=float)
    if len(missing):
        fig, ax = plt.subplots(figsize=(max(6, len(missing) * 0.7), 4))
        missing.plot(kind="bar", ax=ax, color="#4878A8")
        ax.set_ylabel("Missing fraction after row cleaning")
        ax.set_ylim(0, 1)
        ax.tick_params(axis="x", rotation=45)
        fig.tight_layout()
        path = figure_dir / "missingness.png"
        fig.savefig(path, dpi=160)
        plt.close(fig)
        figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": "missingness by column"})
    for column in numeric_columns:
        values = pd.to_numeric(cleaned[column], errors="coerce").dropna()
        if values.empty:
            continue
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.hist(values, bins="auto", color="#4878A8", edgecolor="white")
        ax.set_xlabel(str(column))
        ax.set_ylabel("Count")
        ax.set_title(f"Distribution of {column} (cleaned data)")
        fig.tight_layout()
        path = figure_dir / f"hist_{safe_name(str(column))}.png"
        fig.savefig(path, dpi=160)
        plt.close(fig)
        figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": f"histogram of {column}"})
        if group and group in cleaned and cleaned[group].nunique(dropna=True) > 1:
            labels = sorted(cleaned[group].dropna().map(category_label).unique())
            arrays = grouped_outcomes(cleaned, column, group, labels)
            if any(len(array) for array in arrays):
                fig, ax = plt.subplots(figsize=(max(6, len(labels) * 1.3), 4))
                try:
                    ax.boxplot(arrays, tick_labels=labels, showfliers=True)
                except TypeError:
                    ax.boxplot(arrays, labels=labels, showfliers=True)
                ax.set_xlabel(str(group))
                ax.set_ylabel(str(column))
                ax.set_title(f"{column} by {group}; points beyond whiskers remain visible")
                fig.tight_layout()
                path = figure_dir / f"box_{safe_name(str(column))}_by_{safe_name(str(group))}.png"
                fig.savefig(path, dpi=160)
                plt.close(fig)
                figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": f"grouped boxplot of {column} by {group}"})
    for result in results:
        if result.get("status") != "ok":
            continue
        analysis_id = safe_name(str(result.get("analysis_id", "analysis")))
        analysis_type = result.get("analysis_type")
        if analysis_type == "correlation":
            x_column, y_column = result["x"], result["y"]
            data = cleaned[[x_column, y_column]].apply(pd.to_numeric, errors="coerce").dropna()
            data = data[np.isfinite(data[x_column]) & np.isfinite(data[y_column])]
            fig, ax = plt.subplots(figsize=(5.5, 4.5))
            ax.scatter(data[x_column], data[y_column], alpha=0.65, s=22)
            if result.get("primary", {}).get("test", "").startswith("Pearson") and data[x_column].nunique() > 1:
                slope, intercept = np.polyfit(data[x_column], data[y_column], 1)
                grid = np.linspace(data[x_column].min(), data[x_column].max(), 100)
                ax.plot(grid, intercept + slope * grid, color="#C44E52", linewidth=1.5)
            ax.set_xlabel(str(x_column)); ax.set_ylabel(str(y_column)); ax.set_title(f"Observed pairs: {result.get('analysis_id')}")
            fig.tight_layout()
            path = figure_dir / f"scatter_{analysis_id}.png"
            fig.savefig(path, dpi=160); plt.close(fig)
            figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": f"scatterplot for {result.get('analysis_id')}"})
        if analysis_type in {"independent", "oneway"}:
            outcome, grouping = result["outcome"], result["group"]
            labels = [str(item["label"]) for item in result.get("groups", [])]
            arrays = grouped_outcomes(cleaned, outcome, grouping, labels)
            if not all(len(array) for array in arrays):
                raise ValueError(f"no observations selected for analysis figure {result.get('analysis_id')}; inspect group-label normalization")
            fig, ax = plt.subplots(figsize=(max(6, len(labels) * 1.3), 4))
            try:
                ax.boxplot(arrays, tick_labels=labels, showfliers=True)
            except TypeError:
                ax.boxplot(arrays, labels=labels, showfliers=True)
            ax.set_xlabel(str(grouping)); ax.set_ylabel(str(outcome)); ax.set_title(f"Analysis data: {result.get('analysis_id')}")
            fig.tight_layout()
            path = figure_dir / f"analysis_groups_{analysis_id}.png"
            fig.savefig(path, dpi=160); plt.close(fig)
            figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": f"analysis-specific grouped boxplot for {result.get('analysis_id')}"})
        if analysis_type == "regression":
            diagnostics = pd.DataFrame(result.get("diagnostic_observations", []))
            if diagnostics.empty:
                continue
            diagnostic_path = output_dir / "evidence" / f"regression_{analysis_id}_diagnostics.csv"
            diagnostics.to_csv(diagnostic_path, index=False)
            specifications = [
                ("residual_fitted", "Fitted value", "Residual", diagnostics["fitted"], diagnostics["residual"]),
                ("observed_fitted", "Fitted value", "Observed value", diagnostics["fitted"], diagnostics["observed"]),
            ]
            for suffix, xlabel, ylabel, x_values, y_values in specifications:
                fig, ax = plt.subplots(figsize=(5.5, 4.5))
                ax.scatter(x_values, y_values, alpha=0.6, s=20)
                if suffix == "residual_fitted":
                    ax.axhline(0, color="#C44E52", linewidth=1)
                else:
                    low = float(min(np.min(x_values), np.min(y_values))); high = float(max(np.max(x_values), np.max(y_values)))
                    ax.plot([low, high], [low, high], color="#C44E52", linewidth=1)
                ax.set_xlabel(xlabel); ax.set_ylabel(ylabel); ax.set_title(f"{result.get('analysis_id')}: {suffix}")
                fig.tight_layout()
                path = figure_dir / f"{suffix}_{analysis_id}.png"
                fig.savefig(path, dpi=160); plt.close(fig)
                figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": f"regression diagnostic {suffix}"})
            fig, ax = plt.subplots(figsize=(5.5, 4.5))
            stats.probplot(diagnostics["residual"].to_numpy(float), dist="norm", plot=ax)
            ax.set_title(f"{result.get('analysis_id')}: residual Q-Q")
            fig.tight_layout()
            path = figure_dir / f"qq_{analysis_id}.png"
            fig.savefig(path, dpi=160); plt.close(fig)
            figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": "normal Q-Q plot of regression residuals"})
            fig, ax = plt.subplots(figsize=(6, 4))
            ax.bar(np.arange(len(diagnostics)), diagnostics["cooks_distance"], width=1.0)
            ax.axhline(4 / len(diagnostics), color="#C44E52", linewidth=1, label="4/n screening threshold")
            ax.set_xlabel("Complete-case sequence"); ax.set_ylabel("Cook's distance"); ax.legend()
            fig.tight_layout()
            path = figure_dir / f"cooks_{analysis_id}.png"
            fig.savefig(path, dpi=160); plt.close(fig)
            figures.append({"path": path.relative_to(output_dir).as_posix(), "purpose": "Cook's distance diagnostic"})
    return figures


def environment_record(seed: int) -> dict[str, Any]:
    packages = {}
    for package in ["numpy", "pandas", "scipy", "matplotlib", "openpyxl"]:
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = None
    return {
        "skill_version": SKILL_VERSION,
        "python": sys.version,
        "platform": platform.platform(),
        "packages": packages,
        "random_seed": seed,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "statcore_sha256": sha256(SCRIPT_DIR / "statcore.py"),
        "workflow_sha256": sha256(Path(__file__).resolve()),
    }


def contract_fields(case: dict[str, Any]) -> list[dict[str, Any]]:
    contract = case.get("output_contract", {})
    if isinstance(contract, list):
        fields = []
        for item in contract:
            if isinstance(item, str):
                fields.append({"name": item})
            elif isinstance(item, dict):
                name = item.get("name") or item.get("key") or item.get("field") or item.get("id")
                if name:
                    fields.append({**item, "name": name})
        return fields
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get("properties"), dict):
        required = set(contract.get("required", []))
        return [{"name": name, **(spec if isinstance(spec, dict) else {}), "required": name in required} for name, spec in contract["properties"].items()]
    if "fields" in contract:
        return contract_fields({"output_contract": contract["fields"]})
    if "required" in contract and isinstance(contract["required"], list) and not contract.get("properties"):
        return [{"name": name, "required": True} if isinstance(name, str) else name for name in contract["required"]]
    metadata_keys = {"description", "title", "type", "$schema", "additionalProperties"}
    return [{"name": name, **(spec if isinstance(spec, dict) else {}), "required": True} for name, spec in contract.items() if name not in metadata_keys]


def apply_families(results: list[dict[str, Any]], families: list[dict[str, Any]]) -> None:
    all_ids = [result.get("analysis_id") for result in results]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("analysis IDs must be unique before multiplicity adjustment")
    by_id = {result.get("analysis_id"): result for result in results}
    family_names = [family.get("id", "declared_family") for family in families]
    if len(family_names) != len(set(family_names)):
        raise ValueError("multiplicity family IDs must be unique")
    claimed: dict[str, str] = {}
    for family, family_name in zip(families, family_names):
        ids = family.get("analysis_ids", [])
        if len(ids) != len(set(ids)):
            raise ValueError(f"family {family_name} contains duplicate analysis IDs")
        unknown = [analysis_id for analysis_id in ids if analysis_id not in by_id]
        if unknown:
            raise ValueError(f"family {family_name} references unknown analyses: {unknown}")
        overlap = [analysis_id for analysis_id in ids if analysis_id in claimed]
        if overlap:
            raise ValueError(f"overlapping primary multiplicity families are not allowed: {overlap}; declare a single joint family instead")
        selected = [by_id[analysis_id] for analysis_id in ids]
        p_values = [result.get("primary", {}).get("p_value") if result.get("status") == "ok" else None for result in selected]
        complete = all(p is not None for p in p_values)
        adjusted = holm(p_values) if complete else [None] * len(selected)
        for analysis_id, result, p_adjusted in zip(ids, selected, adjusted):
            claimed[analysis_id] = family_name
            if "primary" in result:
                result["primary"]["p_value_unadjusted"] = result["primary"].get("p_value")
                result["primary"]["p_adjusted_holm"] = p_adjusted
                result["primary"]["multiplicity_family"] = family_name
                result["primary"]["family_members"] = ids
                result["primary"]["p_adjustment_status"] = "ok" if complete else "not estimable because at least one declared family member has no valid primary p-value"


def report_markdown(case_id: str, status: str, cleaning: dict[str, Any], descriptives: dict[str, Any], results: list[dict[str, Any]], environment: dict[str, Any]) -> str:
    def fmt(value: Any) -> str:
        return "not estimable" if value is None else f"{value:.8g}" if isinstance(value, (int, float, np.number)) else str(value)
    lines = [
        f"# Statistical analysis report: {case_id}",
        "",
        f"**Run status:** {status}. Numeric values are stored at full available precision in `analysis_results.json`; displayed values are rounded only for readability.",
        "",
        "## Data accounting",
        "",
        f"Raw rows: **{cleaning['n_raw']}**; cleaned rows: **{cleaning['n_cleaned']}**; excluded rows: **{cleaning['n_excluded']}**.",
        "The exclusion count includes only explicit row removals. Missing outcomes are handled analysis by analysis and therefore can yield different valid sample sizes.",
        "",
        "| Step | Newly excluded | Active rows |",
        "|---|---:|---:|",
    ]
    for step in cleaning["row_flow"]:
        lines.append(f"| {step['step']} | {step.get('n_newly_excluded', '')} | {step['n_active']} |")
    lines.extend(["", "## Descriptive statistics", "", "| Variable | Valid n | Missing | Mean | SD | Median | Q1 | Q3 | Min | Max |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for column, summary in descriptives.get("numeric", {}).items():
        if summary.get("status") != "ok":
            continue
        lines.append(f"| {column} | {summary['n_valid']} | {summary['n_missing']} | {fmt(summary['mean'])} | {fmt(summary['sd_sample'])} | {fmt(summary['median'])} | {fmt(summary['q1'])} | {fmt(summary['q3'])} | {fmt(summary['min'])} | {fmt(summary['max'])} |")
    lines.extend(["", "## Inferential results", ""])
    if not results:
        lines.append("No inferential analysis was requested in the explicit plan; descriptive results are not evidence of group differences.")
    for result in results:
        lines.append(f"### {result.get('analysis_id', 'analysis')}")
        lines.append("")
        if result.get("status") != "ok":
            lines.append(f"**Status:** {result.get('status')}. **Reason:** {result.get('error')}")
            lines.append("")
            continue
        primary = result.get("primary", {})
        if result.get("analysis_type") == "regression":
            fit = result.get("model_fit", {})
            lines.append(f"- Method: ordinary least squares with {('HC3 robust' if result.get('robust_se_primary') else 'model-based')} coefficient intervals; scaled SVD solver.")
            lines.append(f"- Complete n={result.get('n_complete')}; R²={fmt(fit.get('r_squared'))}; adjusted R²={fmt(fit.get('adjusted_r_squared'))}; F={fmt(fit.get('f_statistic'))}; df={fit.get('f_df')}; p={fmt(fit.get('f_p_value'))}.")
            lines.extend(["", "| Term | Estimate | SE | Confidence interval | p |", "|---|---:|---:|---:|---:|"])
            for coefficient in result.get("coefficients", []):
                interval = coefficient.get("confidence_interval", {})
                lines.append(f"| {coefficient.get('term')} | {fmt(coefficient.get('estimate'))} | {fmt(coefficient.get('standard_error'))} | [{fmt(interval.get('lower'))}, {fmt(interval.get('upper'))}] | {fmt(coefficient.get('p_value'))} |")
            lines.append("")
        else:
            lines.append(f"- Method: {primary.get('test', 'not applicable')}.")
            if primary.get("estimate") is not None:
                lines.append(f"- Estimate ({primary.get('estimate_name', 'effect estimate')}): {fmt(primary['estimate'])}.")
            interval = primary.get("confidence_interval")
            if interval:
                lines.append(f"- {interval.get('level', 0.95):.0%} CI: [{fmt(interval.get('lower'))}, {fmt(interval.get('upper'))}] ({interval.get('method')}).")
            if primary.get("p_value") is not None:
                lines.append(f"- Statistic={fmt(primary.get('statistic'))}, df={primary.get('df')}, raw p={fmt(primary['p_value'])}.")
            if primary.get("p_adjusted_holm") is not None:
                lines.append(f"- Holm-adjusted p={fmt(primary['p_adjusted_holm'])}; family={primary.get('multiplicity_family')}.")
            if primary.get("interpretation"):
                lines.append(f"- Interpretation limit: {primary['interpretation']}")
        effect_entries = [("Effect size", result.get("effect_size")), ("Mean/ordinary effect size", result.get("effect_size_mean")), ("Eta squared", result.get("effect_size_eta_squared")), ("Primary-test effect size", primary.get("effect_size"))]
        for label, effect in effect_entries:
            if isinstance(effect, dict) and effect.get("estimate") is not None:
                lines.append(f"- {label} ({effect.get('name', label)}): {fmt(effect.get('estimate'))}.")
                effect_interval = effect.get("confidence_interval")
                if effect_interval:
                    lines.append(f"- Effect-size {effect_interval.get('level', 0.95):.0%} CI: [{fmt(effect_interval.get('lower'))}, {fmt(effect_interval.get('upper'))}] ({effect_interval.get('method', 'declared interval')}).")
        odds_ratio = result.get("effect_size", {}).get("odds_ratio") if isinstance(result.get("effect_size"), dict) else None
        if odds_ratio:
            interval = odds_ratio.get("confidence_interval", {})
            lines.append(f"- Odds ratio (ad/bc): {fmt(odds_ratio.get('estimate'))}; {interval.get('level', 0.95):.0%} CI [{fmt(interval.get('lower'))}, {fmt(interval.get('upper'))}]; zero-cell correction={odds_ratio.get('haldane_anscombe_correction')}.")
        if result.get("posthoc"):
            lines.extend(["", "| Post-hoc contrast | Estimate | Raw p | Adjusted p |", "|---|---:|---:|---:|"])
            for contrast in result["posthoc"]:
                if contrast.get("status", "ok") != "ok":
                    continue
                lines.append(f"| {contrast.get('contrast')} | {fmt(contrast.get('estimate'))} | {fmt(None if contrast.get('p_value_is_familywise_adjusted') else contrast.get('p_value'))} | {fmt(contrast.get('p_adjusted_holm', contrast.get('p_value') if contrast.get('p_adjustment') == 'Games-Howell family-wise' else None))} |")
            lines.append("")
        lines.append("- Full assumptions, effect sizes, intervals, post-hoc contrasts and sensitivity results are in `analysis_results.json`; inspect the corresponding figures before interpretation.")
        lines.append("")
    lines.extend(
        [
            "## Interpretation rules",
            "",
            "A small p-value does not establish practical importance, causation, or absence of bias. Report effect direction and magnitude with its interval. A non-significant result does not establish equivalence. Confidence intervals describe uncertainty in the population estimate under the model, not the range of individual observations.",
            "",
            "## Reproduction",
            "",
            f"Random seed: `{environment['random_seed']}`. Package versions and script hashes are in `evidence/environment.json`; the executed plan, code, cleaning log, query text and row lineage are retained.",
            "",
        ]
    )
    return "\n".join(lines)


def initialize_result(args: argparse.Namespace) -> None:
    input_dir, output_dir, work_dir = Path(args.input).resolve(), Path(args.output).resolve(), Path(args.work).resolve()
    inventory = inspect_inputs(input_dir, output_dir, work_dir)
    case_path = Path(args.case).resolve() if args.case else input_dir / "case.json"
    case = read_json(case_path) if case_path.is_file() else {}
    case_id = str(case.get("case_id") or case.get("id") or "unknown_case")
    fields = contract_fields(case)
    result = {
        "case_id": case_id,
        "status": "partial",
        "summary": "Initialized before analysis; no statistical conclusion is yet available.",
        "sources": [{"inventory": "evidence/input_inventory.json", "n_input_files": inventory["n_files"]}],
        "main_results": [],
        "queries": [],
        "uncertainty": ["Analysis has not completed. Inspect the task, data dictionary, input inventory and any retained failure logs."],
        "change_records": [],
        "artifacts": {"inventory": "evidence/input_inventory.json", "data_dictionary_review": "evidence/data_dictionary_review.md"},
    }
    for field in fields:
        if field.get("required", True) and field["name"] not in result:
            result[field["name"]] = None
    write_json(output_dir / "result.json", result)
    print(json.dumps({"status": "partial", "case_id": case_id, "required_contract_fields": [field["name"] for field in fields if field.get("required", True)], "optional_contract_fields": [field["name"] for field in fields if not field.get("required", True)], "output": str(output_dir)}, ensure_ascii=False, indent=2))


def run_workflow(args: argparse.Namespace) -> None:
    input_dir, output_dir, work_dir = Path(args.input).resolve(), Path(args.output).resolve(), Path(args.work).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case).resolve() if args.case else input_dir / "case.json"
    case = read_json(case_path) if case_path.is_file() else {}
    case_id = str(case.get("case_id") or case.get("id") or args.case_id or "unknown_case")
    plan = read_json(Path(args.plan).resolve()) if args.plan else {}
    inventory = inspect_inputs(input_dir, output_dir, work_dir, plan.get("source"))
    if not plan.get("source"):
        plan["source"] = discover_source(input_dir)
    source = plan["source"]
    raw, source_provenance = load_table(source, input_dir, raw=True)
    if source.get("sql"):
        (output_dir / "queries").mkdir(parents=True, exist_ok=True)
        (output_dir / "queries" / "main_query.sql").write_text(validate_sql(source["sql"]) + ";\n", encoding="utf-8")
    source_path = Path(source_provenance["path"])
    if source_path.suffix.lower() not in {".sqlite", ".sqlite3", ".db"}:
        destination = output_dir / "evidence" / f"original_input{source_path.suffix.lower()}"
        if source_path.resolve() != destination.resolve():
            shutil.copy2(source_path, destination)
    cleaned, cleaning, inferred = clean_data(raw, plan, output_dir)
    plan_path = output_dir / "code" / "analysis_plan.json"
    write_json(plan_path, plan)
    code_dir = output_dir / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(__file__).resolve(), code_dir / "workflow.py")
    shutil.copy2(SCRIPT_DIR / "statcore.py", code_dir / "statcore.py")
    (code_dir / "run_command.txt").write_text("python workflow.py run --input INPUT --case CASE --plan analysis_plan.json --output OUTPUT --work WORK\n", encoding="utf-8")

    queries = []
    for index, query_spec in enumerate(plan.get("queries", [])):
        query_id = safe_name(query_spec.get("id", f"query_{index + 1}"))
        try:
            query = validate_sql(query_spec["sql"])
            database = Path(query_spec.get("database", source_provenance["path"]))
            if not database.is_absolute():
                database = input_dir / database
            with sqlite_connection(database) as connection:
                query_frame = pd.read_sql_query(query, connection)
            query_path = output_dir / "queries" / f"{query_id}.csv"
            query_path.parent.mkdir(parents=True, exist_ok=True)
            query_frame.to_csv(query_path, index=False)
            (output_dir / "queries" / f"{query_id}.sql").write_text(query + ";\n", encoding="utf-8")
            queries.append({"id": query_id, "status": "ok", "sql": query, "database": str(database.resolve()), "database_sha256": sha256(database), "n_rows": len(query_frame), "result": query_path.relative_to(output_dir).as_posix()})
        except Exception as exc:
            queries.append({"id": query_id, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "sql": query_spec.get("sql")})

    level = float(plan.get("confidence_level", 0.95))
    numeric_columns = plan.get("descriptive_columns", inferred["numeric_columns"])
    categorical_columns = plan.get("categorical_columns", [])
    group = plan.get("group_column")
    descriptives = {
        "confidence_level": level,
        "numeric": {column: descriptive(cleaned[column], level) for column in numeric_columns},
        "categorical": {column: categorical_summary(cleaned[column]) for column in categorical_columns},
        "grouped_numeric": grouped_descriptives(cleaned, numeric_columns, group, level) if group else {},
        "units": plan.get("units", {}),
        "unit_note": "Units are transcribed only from supplied documentation; blank units remain unknown.",
    }
    for column, unit in plan.get("units", {}).items():
        if column in descriptives["numeric"]:
            descriptives["numeric"][column]["unit"] = unit
    write_json(output_dir / "descriptive_statistics.json", descriptives)

    results = []
    for index, spec in enumerate(plan.get("analyses", [])):
        spec = {**spec, "confidence_level": spec.get("confidence_level", level), "seed": spec.get("seed", plan.get("seed", 20261216))}
        analysis_id = spec.get("id", f"{spec.get('type', 'analysis')}_{index + 1}")
        spec["id"] = analysis_id
        try:
            results.append(run_analysis(cleaned, spec))
        except Exception as exc:
            results.append({"analysis_id": analysis_id, "analysis_type": spec.get("type"), "status": "failed", "error": f"{type(exc).__name__}: {exc}", "requested_specification": spec, "required_action": "Resolve data/design mismatch or report a partial result; do not substitute a more convenient test silently."})
    apply_families(results, plan.get("multiplicity_families", []))
    write_json(output_dir / "analysis_results.json", results)

    figures = make_figures(cleaned, numeric_columns, categorical_columns, group, output_dir, results)
    environment = environment_record(int(plan.get("seed", 20261216)))
    write_json(output_dir / "evidence" / "environment.json", environment)
    write_json(output_dir / "evidence" / "query_log.json", queries)
    failures = [result for result in results if result.get("status") != "ok"] + [query for query in queries if query.get("status") != "ok"]
    status = "partial" if failures or not case else "complete"
    uncertainties = list(plan.get("uncertainty", []))
    if not plan.get("units"):
        uncertainties.append("Units were not supplied to the workflow; confirm them from the case data dictionary before reporting.")
    if cleaning["outliers"]["n_flagged_cells"]:
        uncertainties.append("Statistical outlier flags are screening diagnostics, not proof of measurement error; see outlier_flags.csv and the declared policy.")
    if any(result.get("status") != "ok" for result in results):
        uncertainties.append("One or more requested analyses failed; their errors and limits are retained instead of substituted with silent fallback results.")
    fields = contract_fields(case)
    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "summary": f"Processed {len(raw)} raw rows and retained {len(cleaned)} cleaned rows; completed {sum(result.get('status') == 'ok' for result in results)} of {len(results)} requested inferential analyses.",
        "sources": [{"input": source_provenance, "inventory": "evidence/input_inventory.json"}],
        "main_results": results,
        "descriptive_statistics": descriptives,
        "data_quality": cleaning,
        "figures": figures,
        "queries": queries,
        "uncertainty": uncertainties,
        "change_records": cleaning["row_flow"] + [{"step": "type_and_missing_conversion", "details": "See evidence/cleaning_log.json for raw tokens, invalid coercions and range changes."}],
        "artifacts": {"cleaned_data": "cleaned.csv", "report": "report.md", "analysis_results": "analysis_results.json", "descriptive_results": "descriptive_statistics.json", "evidence_directory": "evidence", "code_directory": "code", "figures_directory": "figures"},
        "environment": environment,
    }
    missing_contract = []
    for field in fields:
        name = field["name"]
        if field.get("required", True) and name not in result:
            result[name] = None
            missing_contract.append(name)
    if missing_contract:
        result["status"] = "partial"
        result["uncertainty"].append("Output-contract fields not automatically mapped remain null and require case-specific completion: " + ", ".join(missing_contract))
    report = report_markdown(case_id, result["status"], cleaning, descriptives, results, environment)
    (output_dir / "report.md").write_text(report, encoding="utf-8")
    audit = {
        "case_id": case_id,
        "contract_fields": fields,
        "unmapped_fields": missing_contract,
        "all_required_contract_keys_present": all(field["name"] in result for field in fields if field.get("required", True)),
        "optional_contract_fields_omitted": [field["name"] for field in fields if not field.get("required", True) and field["name"] not in result],
        "nonempty_contract_fields": [field["name"] for field in fields if result.get(field["name"]) is not None and result.get(field["name"]) != "" and result.get(field["name"]) != [] and result.get(field["name"]) != {}],
        "note": "Key presence is not semantic validation. Populate every required field with actual case results and run validate_result.py before completion.",
    }
    write_json(output_dir / "evidence" / "contract_audit.json", audit)
    write_json(output_dir / "result.json", result)
    print(json.dumps({"status": result["status"], "case_id": case_id, "raw_rows": len(raw), "cleaned_rows": len(cleaned), "analyses": len(results), "failed_analyses": len([r for r in results if r.get('status') != 'ok']), "unmapped_contract_fields": missing_contract, "output": str(output_dir)}, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    inspect_parser = subparsers.add_parser("inspect", help="hash inputs and inspect tabular/SQLite schemas")
    inspect_parser.add_argument("--input", default="/input")
    inspect_parser.add_argument("--output", default="/app/output")
    inspect_parser.add_argument("--work", default="/app/work")
    init_parser = subparsers.add_parser("init", help="inspect inputs and save an honest partial result before analysis")
    for name, default in [("input", "/input"), ("output", "/app/output"), ("work", "/app/work")]:
        init_parser.add_argument(f"--{name}", default=default)
    init_parser.add_argument("--case", default=None)
    run_parser = subparsers.add_parser("run", help="execute an explicit analysis plan")
    for name, default in [("input", "/input"), ("output", "/app/output"), ("work", "/app/work")]:
        run_parser.add_argument(f"--{name}", default=default)
    run_parser.add_argument("--case", default=None)
    run_parser.add_argument("--case-id", default=None)
    run_parser.add_argument("--plan", default=None, help="JSON analysis plan; omit only for an unambiguous descriptive-only run")
    args = parser.parse_args()
    if args.command == "inspect":
        inventory = inspect_inputs(Path(args.input).resolve(), Path(args.output).resolve(), Path(args.work).resolve())
        print(json.dumps({"status": "ok", "n_files": inventory["n_files"], "inventory": str(Path(args.output) / "evidence" / "input_inventory.json")}, indent=2))
    elif args.command == "init":
        initialize_result(args)
    else:
        run_workflow(args)


if __name__ == "__main__":
    main()

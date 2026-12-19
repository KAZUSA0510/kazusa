"""Verify a finished panel or preflight a case result without changing it."""

import csv
import math
import statistics as st
from collections import Counter

from model import build
from sources import digest, load, need, read_source


def verify(d):
    a = load(d / "audit.json")
    need(a["status"] in ("review", "rendered"), "Interrupted or failed run")
    for f, h in a["sha256"].items():
        need((d / f).is_file() and digest(d / f) == h, "Missing or modified file: " + f)
    s = load(d / "recipe.json")
    raw, _ = read_source({"file": d / "snapshot.jsonl"})
    m = load(d / "marks.json")
    c = load(d / "clean.json")
    p = build(s, raw)
    need(m == p["marks"] and c == p["clean"], "Cannot reconstruct marks or cohort")
    need(len(m) == a["mark_count"] and len(c) == a["used"] and len(raw) == a["records"], "Incorrect totals")
    ids = Counter(r["row"] for r in c)
    if s["kind"] == "corr":
        need(all(Counter(r["rows"]) == ids for r in m), "Wrong matrix denominator")
    else:
        need(Counter(i for r in m for i in r["rows"]) == ids, "Duplicate or missing row mapping")
    need(all(len(r["rows"]) == r["n"] for r in m), "Incorrect n")
    with (d / "statistics.csv").open(encoding="utf8", newline="") as f:
        stats = list(csv.DictReader(f))
    need(len(stats) == len(p["statistics"]), "Missing statistic rows")
    independently_check(s, raw, m, c, stats, a["export"])
    if a["export"].get("svg"):
        from geometry import measure

        measure(d / "figure.svg", s, m, a["export"])
    return {
        "recalculated": True,
        "status": a["status"],
        "records": len(raw),
        "used": len(c),
        "marks": len(m),
        "file_count": len(a["sha256"]),
        "review": a["review"],
        "warnings": a["warnings"],
    }


def independently_check(s, raw, m, c, stats, export):
    """Different formulas for exported statistics, independent of model.describe."""
    from datetime import date

    import numpy as np

    def close(a, b, key):
        if b is None:
            need(a is None or a == "", "Unexpected value: " + key)
        else:
            need(
                math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-11),
                "Recalculation differs: " + key,
            )

    def value(i, f):
        v = str(raw[i - 1][f]).strip()
        if s.get("xscale") == "date" and f == s["x"]:
            return (date.fromisoformat(v) - date(1970, 1, 1)).days
        return float(v)

    k = s["kind"]
    groups = {}
    for r in c:
        i = r["row"]
        name = str(raw[i - 1][s["group"]]).strip() if s.get("group") else "All"
        need(r["series"] == name, "Series mismatch")
        groups.setdefault(name, []).append(i)
        for f, v in r["v"].items():
            close(v, value(i, f), f)
    for z in stats:
        col = z["field"]
        v = [value(i, col) for i in groups[z["series"]]]
        q = np.quantile(v, [0, 0.25, 0.5, 0.75, 1])
        for key, num in zip(["min", "q1", "median", "q3", "max"], q):
            close(z[key], num, key)
        close(z["mean"], np.mean(v), "mean")
        close(z["n"], len(v), "group n")
        close(z["sd"], np.std(v, ddof=1) if len(v) > 1 else None, "sd")
    for a in m:
        ids = a["rows"]
        if k in ("scatter", "line"):
            for u in ("x", "y"):
                close(a[u], value(ids[0], s[u]), u)
        elif k == "hist":
            last = a == m[-1]
            need(
                a["y"] == len(ids)
                and all(
                    a["x"] <= value(i, s["x"])
                    and (value(i, s["x"]) <= a["right"] if last else value(i, s["x"]) < a["right"])
                    for i in ids
                ),
                "Bin membership",
            )
        elif k == "corr":
            x = [value(i, a["x_field"]) for i in ids]
            y = [value(i, a["y_field"]) for i in ids]
            close(a["value"], st.correlation(x, y), "Pearson r")
        else:
            need(set(ids) == set(groups[a["series"]]), "Wrong group membership")
            v = np.array([value(i, s["y"]) for i in ids])
            q, med, u = np.quantile(v, [0.25, 0.5, 0.75])
            e = s.get("error")
            if k == "box":
                close(a["q1"], q, "Q1")
                close(a["q3"], u, "Q3")
                core = v[(v >= q - 1.5 * (u - q)) & (v <= u + 1.5 * (u - q))]
                lo, hi, mid = min(core), max(core), med
            elif e == "iqr":
                lo, hi, mid = q, u, med
            else:
                mid = np.mean(v)
                lo = hi = None
                if e != "none" and len(v) > 1:
                    half = np.std(v, ddof=1)
                    if e in ("sem", "ci95"):
                        half /= np.sqrt(len(v))
                    if e == "ci95":
                        from scipy.stats import t

                        half *= t.isf(0.025, len(v) - 1)
                    lo, hi = mid - half, mid + half
            for key, num in zip(["lo", "y", "hi"], [lo, mid, hi]):
                close(a[key], num, key)
    for axis in ("x", "y"):
        low, high = sorted(export[axis + "lim"])
        keys = [axis]
        if axis == "y":
            keys += ["lo", "hi"]
        else:
            keys += ["right"]
        coord = [a[key] for a in m for key in keys if a.get(key) is not None]
        if k == "box" and axis == "y":
            coord.extend(f["y"] for a in m for f in a["fliers"])
        tol = max(1, high - low) * 1e-9
        need(low - tol <= min(coord) and max(coord) <= high + tol, "Mark clipped on " + axis)
    if k == "hist":
        close(export["ylim"][0], 0, "count baseline")


def contract(case, out):
    need(
        isinstance(out, dict) and case.get("case_id") is not None and out.get("case_id") == case["case_id"],
        "Missing or wrong case_id",
    )
    schema = case.get("output_contract")
    fields, missing, empty, bad = [], [], [], []

    def names(v):
        if isinstance(v, dict):
            return list(v)
        if isinstance(v, list):
            return [
                i if isinstance(i, str) else i.get("name") or i.get("field") or i.get("key")
                for i in v
                if isinstance(i, (dict, str))
            ]
        return []

    if isinstance(schema, dict):
        for k in ("required", "required_fields", "fields", "properties", "required_keys", "output_fields"):
            fields.extend(names(schema.get(k)))
        if not fields and not any(k in schema for k in ("required", "type", "properties")):
            fields = list(schema)
    else:
        fields = names(schema)
    fields = sorted({f for f in fields if isinstance(f, str)})
    missing = [f for f in fields if f not in out]
    empty = [f for f in fields if f in out and out[f] in (None, "", [], {})]
    types = {
        "number": (int, float),
        "integer": (int,),
        "array": (list,),
        "object": (dict,),
        "string": (str,),
        "boolean": (bool,),
        "null": (type(None),),
    }

    def walk(x, path, desc):
        if not isinstance(desc, dict):
            desc = {}
        kind = desc.get("type")
        if isinstance(kind, str) and kind in types and type(x) not in types[kind]:
            bad.append(path + " expected " + kind)
        if "enum" in desc and isinstance(desc["enum"], list) and x not in desc["enum"]:
            bad.append(path + " outside enum")
        if isinstance(x, dict):
            for a in names(desc.get("required")):
                if a and a not in x:
                    bad.append(path + "." + a + " missing")
            props = desc.get("properties") or {}
            for k, v in x.items():
                walk(v, path + "." + k, props.get(k) if isinstance(props, dict) else {})
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]", desc.get("items"))
        elif isinstance(x, float):
            need(math.isfinite(x), f"Nonfinite number at {path}")

    walk(out, "$", schema)
    return {
        "case_id": case["case_id"],
        "candidate_keys": fields,
        "missing": missing,
        "empty_check_meaning": empty,
        "schema_warnings": bad,
        "action": "Inspect original output_contract, values and referenced artifacts manually. Candidate keys may include optional fields or instructions.",
    }

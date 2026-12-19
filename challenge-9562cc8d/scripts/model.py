"""Map a declared question to auditable marks. Never infer roles from column order."""

import itertools
import statistics as st
from datetime import date
from math import isfinite, sqrt

from sources import SRC, need

SCHEMES = {"scatter", "line", "interval", "box", "hist", "corr"}
OPTIONS = SRC | {
    "kind",
    "x",
    "y",
    "group",
    "order",
    "columns",
    "title",
    "labels",
    "units",
    "purpose",
    "source",
    "panel",
    "missing",
    "ranges",
    "xscale",
    "yscale",
    "error",
    "width_mm",
    "height_mm",
    "dpi",
    "font",
    "check",
    "bins",
    "lang",
    "id",
}
ERROR = {
    "none": "mean only",
    "sd": "mean ± sample SD (n−1)",
    "sem": "mean ± SEM (sample SD / √n)",
    "ci95": "mean and two-sided 95% Student t CI (df = n−1)",
    "iqr": "median and Q1–Q3 (linear quantiles)",
}


def roles(s):
    need(not set(s) - OPTIONS, "Unknown options: " + str(set(s) - OPTIONS))
    k = s["kind"]
    need(k in SCHEMES, "kind must be one of " + str(sorted(SCHEMES)))
    g = s.get("group")
    bykind = {
        "corr": {"columns"},
        "hist": {"x", "bins"},
        "scatter": {"x", "y", "group", "order", "xscale", "yscale"},
        "line": {"x", "y", "group", "order", "xscale", "yscale"},
        "box": {"y", "group", "order"},
        "interval": {"y", "group", "order", "error"},
    }
    extra = (set(s) & set.union(*bykind.values())) - bykind[k]
    need(not extra, f"Inapplicable options for {k}: {extra}")
    need("order" not in s or g, "order requires group")
    need(not set(s).intersection({"map"}), "map belongs under check")
    need(isinstance(s.get("missing", []), list), "missing must be a list")
    if k == "corr":
        num = s["columns"]
        need(
            isinstance(num, list) and 2 <= len(num) <= 18 and not g,
            "corr needs 2–18 numeric columns and no group",
        )
    elif k == "hist":
        num = [s["x"]]
        need(not g, "Use separate histograms with common bins for groups")
    else:
        num = ([s["x"]] if k in ("scatter", "line") else []) + [s["y"]]
        if k in ("box", "interval"):
            need(g, "group is required for a comparison")
    need(all(isinstance(f, str) and f.strip() for f in num), "Numeric roles must name fields")
    need(len(set(num)) == len(num) and g not in num and s.get("id") not in num, "Roles must be distinct")
    labels = s.get("labels", {})
    labels_present = [labels.get(f, f).strip() for f in num + ([g] if g else [])]
    need(
        all(labels_present) and len(set(labels_present)) == len(labels_present),
        "Ambiguous or blank display labels",
    )
    if k == "interval":
        need(s.get("error") in ERROR, "Declare error explicitly: " + str(list(ERROR)))
    if k != "interval":
        need("error" not in s, "error applies only to interval")
    for a in ("x", "y"):
        scale = s.get(a + "scale", "linear")
        need(
            scale == "linear"
            or (k in ("scatter", "line") and (scale == "log" or (a == "x" and scale == "date"))),
            "Use linear, log for scatter/line, or ISO date for x",
        )
    need(s.get("lang", "en") in ("en", "zh"), "lang must be en or zh")
    need(
        all(isinstance(s.get(a), str) and s[a].strip() for a in ("title", "purpose", "source")),
        "Supply a title, purpose and source reference",
    )
    need(set(s.get("ranges", {})) <= set(num), "Ranges must name plotted numeric fields")
    return num


def describe(seq):
    n = len(seq)
    if not n:
        return {"n": 0}
    a = sorted(seq)

    def q(p):
        u = p * (n - 1)
        j = int(u)
        return a[j] + (a[min(j + 1, n - 1)] - a[j]) * (u - j)

    return {
        "n": n,
        "min": a[0],
        "q1": q(0.25),
        "median": st.median(a),
        "q3": q(0.75),
        "max": a[-1],
        "mean": st.fmean(a),
        "sd": st.stdev(a) if n > 1 else None,
    }


def bounds(v, e):
    if e == "iqr":
        return v["median"], v["q1"], v["q3"]
    m = v["mean"]
    if v["n"] < 2 or e == "none":
        return m, None, None
    d = v["sd"]
    if e in ("sem", "ci95"):
        d /= sqrt(v["n"])
    if e == "ci95":
        from scipy.stats import t

        d *= float(t.ppf(0.975, v["n"] - 1))
    return m, m - d, m + d


def build(s, raw):
    num = roles(s)
    k, g = s["kind"], s.get("group")
    required = num + ([g] if g else []) + ([s["id"]] if "id" in s else [])
    need(set(required) <= set(raw[0]), "Absent fields: " + str(set(required) - set(raw[0])))
    for key in ("labels", "units"):
        need(
            set(s.get(key, {})) <= set(raw[0]),
            f"Unknown {key} field(s): {set(s.get(key, {})) - set(raw[0])}",
        )
    missing = {"", *map(str, s.get("missing", []))}
    warnings = []
    critical = []
    issues = []
    if "id" in s:
        ids = [r[s["id"]] for r in raw]
        if None in ids or len(set(ids)) != len(ids) or any(str(a).strip() in missing for a in ids):
            critical.append("Selected ID is missing or non-unique; verify the observational unit.")
    dates = s.get("xscale") == "date"
    units = s.get("units", {})
    for a in num:
        if not units.get(a) and not (a == s.get("x") and dates):
            warnings.append(f"Unit unspecified for {a}; verify dictionary. Do not infer.")
    seen = {}
    clean = []
    for i, row in enumerate(raw, 1):
        group = str(row[g]).strip() if g and row[g] is not None else ("" if g else "All")
        reason = []
        if g and row[g] is not None and str(row[g]) != group:
            issues.append(
                {"row": i, "field": g, "reason": "outer whitespace", "action": "trimmed for grouping"}
            )
        token = tuple(row.values())
        if token in seen:
            issues.append(
                {
                    "row": i,
                    "field": "*",
                    "reason": f"identical to record {seen[token]}",
                    "action": "retained before filtering",
                }
            )
        seen.setdefault(token, i)
        if g and group in missing:
            reason.append((g, "missing group"))
        v = {}
        for a in num:
            z = str(row[a]).strip()
            if row[a] is None or z in missing:
                reason.append((a, "missing"))
                continue
            try:
                value = (
                    (date.fromisoformat(z) - date(1970, 1, 1)).days if dates and a == s["x"] else float(z)
                )
                if not isfinite(value):
                    raise ValueError()
            except (TypeError, ValueError, OverflowError):
                critical.append(f"Invalid values excluded from {a}; verify parsing and missing codes")
                reason.append((a, "invalid numeric/date or nonfinite"))
                continue
            if (
                (a == s.get("x") and s.get("xscale") == "log")
                or (a == s.get("y") and s.get("yscale") == "log")
            ) and value <= 0:
                critical.append(f"Nonpositive values incompatible with log scale ({a}); revisit scale.")
                reason.append((a, "log domain"))
                continue
            if a in s.get("ranges", {}):
                lo, hi = s["ranges"][a]
                if (lo is not None and value < lo) or (hi is not None and value > hi):
                    issues.append(
                        {
                            "row": i,
                            "field": a,
                            "reason": "outside declared review range",
                            "action": "retained; confirm",
                        }
                    )
                    critical.append("Values outside declared review range")
            v[a] = value
        for field, why in reason:
            issues.append({"row": i, "field": field, "reason": why, "action": "excluded from this panel"})
        if not reason:
            clean.append({"row": i, "series": group, "v": v})
    need(clean, "No valid complete rows. Inspect units, missing codes, date format and field roles.")
    if k == "line" and len(clean) < len(raw):
        raise ValueError(
            "Missing or invalid line input. Split into contiguous segments explicitly; never bridge gaps."
        )
    groups = list(dict.fromkeys(r["series"] for r in clean))
    if "order" in s:
        need(isinstance(s["order"], list), "order must be an array")
        order = list(map(str, s["order"]))
        need(
            len(groups) == len(order) and set(groups) == set(order),
            "Order must name each surviving group once",
        )
        groups = order
    need(
        len(groups) <= (14 if k in ("box", "interval") else 6),
        "Too many groups; split into panels, keep all levels",
    )
    if g:
        lost = {str(r[g]).strip() for r in raw if r[g] is not None} - missing - set(groups)
        if lost:
            critical.append("Entire groups lost: " + str(sorted(lost)))
    marks = []
    stats = []

    def add(series, rows, **data):
        marks.append(dict(series=series, n=len(rows), rows=[r["row"] for r in rows], **data))

    for j, name in enumerate(groups):
        part = [r for r in clean if r["series"] == name]
        for a in num:
            vec = [r["v"][a] for r in part]
            meta = describe(vec)
            stats.append(dict(series=name, field=a, **meta))
            if len(vec) >= 4 and not (dates and a == s.get("x")):
                d = 1.5 * (meta["q3"] - meta["q1"])
                for r, z in zip(part, vec):
                    if z < meta["q1"] - d or z > meta["q3"] + d:
                        issues.append(
                            {
                                "row": r["row"],
                                "field": a,
                                "reason": "outside within-group 1.5 IQR fences",
                                "action": "retained",
                            }
                        )
        if k in ("scatter", "line"):
            if k == "line":
                part = sorted(part, key=lambda r: r["v"][s["x"]])
                need(
                    len({r["v"][s["x"]] for r in part}) == len(part),
                    "Multiple y per x; specify units/aggregation before connecting",
                )
                if len(part) < 2:
                    critical.append("Insufficient observations for trend")
            for r in part:
                add(name, [r], x=r["v"][s["x"]], y=r["v"][s["y"]])
        if k in ("interval", "box"):
            v = stats[-1]
            if len(part) < 2:
                warnings.append(f"{name}: n=1; no sample variance or inferential interval")
            if k == "interval":
                m, lo, hi = bounds(v, s["error"])
                add(name, part, x=j, y=m, lo=lo, hi=hi)
            else:
                d = 1.5 * (v["q3"] - v["q1"])
                low, high = v["q1"] - d, v["q3"] + d
                central = [z for z in vec if low <= z <= high]
                add(
                    name,
                    part,
                    x=j,
                    y=v["median"],
                    lo=min(central),
                    hi=max(central),
                    q1=v["q1"],
                    q3=v["q3"],
                    fliers=[{"row": r["row"], "y": z} for r, z in zip(part, vec) if z < low or z > high],
                )
        if k == "hist":
            import numpy as np

            bins = s.get("bins", "auto")
            if isinstance(bins, int):
                need(1 <= bins <= 200, "Use 1–200 bins")
            edges = np.histogram_bin_edges(vec, bins=bins)
            need(
                2 <= len(edges) <= 201
                and np.isfinite(edges).all()
                and all(np.diff(edges) > 0)
                and edges[0] <= min(vec)
                and max(vec) <= edges[-1],
                "Use 1–200 increasing bins covering all values",
            )
            need(
                np.allclose(np.diff(edges), np.diff(edges)[0], rtol=1e-8, atol=0),
                "Use equal-width bins for counts; unequal widths need density",
            )
            ii = np.minimum(np.searchsorted(edges, vec, side="right") - 1, len(edges) - 2)
            for f, (a, b) in enumerate(itertools.pairwise(edges)):
                rr = [r for r, u in zip(part, ii) if u == f]
                add(name, rr, x=float(a), right=float(b), y=len(rr))
        if k == "corr":
            import numpy as np

            vals = np.array([[r["v"][a] for a in num] for r in part])
            need(
                len(part) >= 3 and (np.ptp(vals, axis=0) > 0).all(),
                "Pearson r requires variation and here at least three complete rows",
            )
            co = np.corrcoef(vals, rowvar=False)
            for i, a in enumerate(num):
                for h, b in enumerate(num):
                    add(name, part, x=h, y=i, x_field=b, y_field=a, value=float(co[i, h]))
    return {
        "kind": k,
        "fields": num,
        "n_raw": len(raw),
        "n": len(clean),
        "groups": groups,
        "statistics": stats,
        "issues": issues,
        "marks": marks,
        "clean": clean,
        "warnings": list(dict.fromkeys(warnings)),
        "review": list(dict.fromkeys(critical)),
    }

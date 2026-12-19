"""Commands: scan INPUT | draw SPEC.json NEW_DIR | verify DIR | contract CASE.json RESULT.json"""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

from model import ERROR, build, roles
from sources import (
    SRC,
    csvout,
    digest,
    load,
    need,
    profile,
    read_source,
    reconcile,
    save,
    scan,
)


def snapshot(dst, rows):
    with dst.open("w", encoding="utf8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n")


def caption(s, p):
    from draw import lab

    k = s["kind"]
    zh = s.get("lang") == "zh"
    names = ", ".join(lab(s, a) for a in p["fields"])
    ns = Counter(r["series"] for r in p["clean"])
    groups = "; ".join(f"{a} n={ns[a]}" for a in p["groups"])
    group = lab(s, s["group"]) + " — " + groups if s.get("group") else ""
    note = {
        "scatter": "One point per complete observation; exact overlaps are possible.",
        "line": "Points joined in increasing x order within each series; segments are guides only.",
        "box": "Median, Q1–Q3 (linear); whiskers to extreme observations inside 1.5 IQR fences. Points beyond are retained.",
        "interval": ERROR.get(s.get("error"), "") + ".",
        "hist": "Counts in left-closed, right-open bins; final right edge included.",
        "corr": "Pearson r on common complete rows, scale −1 to +1. Association does not establish causality.",
    }[k]
    if zh:
        err = {
            "sd": "均值 ± 样本标准差（分母 n−1）",
            "sem": "均值 ± 标准误（样本标准差除以 √n）",
            "ci95": "均值及双侧 95% Student t 置信区间（自由度 n−1）",
            "iqr": "中位数及第 25 至 75 百分位数（线性插值）",
            "none": "仅标示均值",
        }
        note = {
            "scatter": "每个完整观测对应一个点，相同坐标的点可能重叠。",
            "line": "各组按横坐标递增连接，线段仅辅助读图。",
            "box": "箱体表示线性插值所得的上下四分位数，中线为中位数，须端为 1.5 倍四分位距界内最远观测，界外点保留。",
            "hist": "频数按左闭右开区间统计，末箱包含右端点。",
            "interval": err.get(s.get("error"), "") + "。",
            "corr": "统一完整样本的 Pearson 相关系数，色标范围为 −1 至 +1。相关性不代表因果。",
        }[k]
        parts = [
            s["title"],
            s["purpose"],
            names,
            group,
            f"共 {p['n_raw']} 条，图示 {p['n']} 条，剔除 {p['n_raw'] - p['n']} 条。",
            note,
            "数据来源为 " + s["source"],
        ]
    else:
        parts = [
            s["title"],
            s["purpose"],
            names,
            group,
            f"Shown n={p['n']} of {p['n_raw']} records ({p['n_raw'] - p['n']} excluded).",
            note,
            "Source — " + s["source"],
        ]
    unknown = [
        a
        for a in p["fields"]
        if not s.get("units", {}).get(a) and not (s.get("xscale") == "date" and s.get("x") == a)
    ]
    if unknown:
        parts.append(
            ("以下变量未提供单位：" if zh else "Units unspecified for ")
            + ", ".join(lab(s, a) for a in unknown)
        )
    for a in ("x", "y"):
        if s.get(a + "scale") == "log":
            parts.append(
                a
                + (
                    " 轴使用以 10 为底的对数刻度，标示原值。"
                    if zh
                    else " uses a base-10 log scale. Ticks give original values."
                )
            )
    if p["n_raw"] > p["n"]:
        parts.append(
            "仅纳入本图字段完整且取值有效的观测，详见 issues.csv。"
            if zh
            else "Only complete, valid observations for this panel were used. See issues.csv."
        )
    if k == "scatter":
        count = len(p["marks"]) - len({(a["x"], a["y"]) for a in p["marks"]})
        if count:
            parts.append(
                f"同坐标的额外观测共 {count} 条，未抖动或去重。"
                if zh
                else f"{count} observations share coordinates with an earlier point. No jitter or deduplication."
            )
    if k == "interval" and s.get("error") in ("sd", "sem", "ci95") and any(v == 1 for v in ns.values()):
        parts.append("单次观测不画误差线。" if zh else "No error bar for singleton groups.")
    if s.get("panel"):
        parts[0] = "(" + str(s["panel"]) + ") " + parts[0]
    return "\n\n".join(filter(None, parts)) + "\n"


def run(spec, d):
    d = Path(d)
    need(not d.exists() or (d.is_dir() and not list(d.iterdir())), f"Use a new, empty directory: {d}")
    d.mkdir(parents=True, exist_ok=True)
    report = {"status": "incomplete", "review": [], "warnings": []}
    save(d / "audit.json", report)
    try:
        s = load(spec)
        num = roles(s)
        root = Path(spec).resolve().parent
        raw, src = read_source(dict(s, file=root / s["file"]))
        snapshot(d / "snapshot.jsonl", raw)
        if src.get("sql"):
            (d / "primary.sql").write_text(src["sql"] + "\n", encoding="utf8")
        save(d / "source.json", {"primary": src, "profile": profile(raw), "declared": s})
        repeat = {a: v for a, v in s.items() if a not in SRC}
        repeat["file"] = "snapshot.jsonl"
        compare = None
        if "check" in s:
            chk = s["check"]
            need(set(chk) <= SRC | {"numeric"}, "Unknown check options")
            other, src2 = read_source(dict(chk, file=root / chk["file"]))
            if src2.get("sql"):
                (d / "compare.sql").write_text(src2["sql"] + "\n", encoding="utf8")
            mapping = chk.get("map", {a: a for a in raw[0]})
            compare = reconcile(
                raw, other, mapping, num, numeric=chk.get("numeric"), protect=(s.get("id"), s.get("group"))
            )
            report["comparison"] = {
                a: compare[a] for a in ("equal", "exact_text_equal", "numeric", "inferred_numeric")
            }
            if not compare["equal"]:
                report["review"].append("Cross-source mismatch; inspect comparison.json")
            compare["source"] = src2
            save(d / "comparison.json", compare)
            snapshot(d / "second.jsonl", other)
            repeat["check"] = {"file": "second.jsonl", "map": mapping, "numeric": compare["numeric"]}
        save(d / "recipe.json", repeat)
        (d / "code").mkdir()
        for fname in ("fig.py", "draw.py", "model.py", "sources.py", "audit.py", "geometry.py"):
            shutil.copyfile(Path(__file__).with_name(fname), d / "code" / fname)
        p = build(s, raw)
        report.update(
            records=p["n_raw"], used=p["n"], excluded=p["n_raw"] - p["n"], mark_count=len(p["marks"])
        )
        report["review"].extend(p["review"])
        report["warnings"].extend(p["warnings"])
        save(d / "marks.json", p["marks"])
        save(d / "clean.json", p["clean"])
        csvout(d / "statistics.csv", list(p["statistics"][0]), p["statistics"])
        csvout(d / "issues.csv", ["row", "field", "reason", "action"], p["issues"])
        report["issue_counts"] = dict(
            Counter(
                a["reason"] if not a["reason"].startswith("identical") else "duplicate_excess"
                for a in p["issues"]
            )
        )
        save(d / "audit.json", report)
        from draw import render

        details = render(s, p, d)
        (d / "caption.md").write_text(caption(s, p), encoding="utf8")
        report["review"].extend(details.pop("review"))
        from importlib.metadata import version

        report["versions"] = {
            k: version(k)
            for k in ["Pillow", "numpy", "matplotlib"] + (["scipy"] if s.get("error") == "ci95" else [])
        }
        report["export"] = details
        report["checks"] = [
            "independent summary and mark recalculation",
            "cohort, multiplicity and plot limits",
            "file hashes",
        ]
        report["status"] = "review" if report["review"] else "rendered"
        report["sha256"] = {
            f.relative_to(d).as_posix(): digest(f)
            for f in sorted(d.rglob("*"))
            if f.is_file() and f.name != "audit.json" and "__pycache__" not in f.parts
        }
        save(d / "audit.json", report)
        from audit import verify

        verify(d)
    except Exception as e:
        report.update(status="failed", error=f"{type(e).__name__}: {e}")
        save(d / "audit.json", report)
        raise
    return {k: v for k, v in report.items() if k not in {"sha256", "export", "checks", "versions"}}


def main(argv):
    if len(argv) == 2 and argv[0] == "scan":
        scan(argv[1])
    elif len(argv) == 3 and argv[0] == "draw":
        print(json.dumps(run(*argv[1:]), ensure_ascii=False))
    elif len(argv) == 2 and argv[0] == "verify":
        from audit import verify

        print(json.dumps(verify(Path(argv[1])), ensure_ascii=False))
    elif len(argv) == 3 and argv[0] == "contract":
        from audit import contract

        result = contract(load(argv[1]), load(argv[2]))
        files = load(argv[2]).get("artifacts", [])
        root = Path(argv[2]).resolve().parent
        unfound = []
        for entry in files if isinstance(files, list) else []:
            name = (
                entry if isinstance(entry, str) else entry.get("path") if isinstance(entry, dict) else None
            )
            if isinstance(name, str) and "://" not in name and not (root / name).is_file():
                unfound.append(name)
        result["unresolved_artifact_paths"] = unfound
        print(json.dumps(result, ensure_ascii=False))
        if result["schema_warnings"] or unfound:
            sys.exit(2)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as e:  # noqa: BLE001 - CLI maps failures to a nonzero exit
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2)

"""Lossless tabular input, explicit schema selection and cross-source checks."""

import csv
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

DB = {".db", ".sqlite", ".sqlite3", ".db3"}
TABLE = DB | {".csv", ".tsv", ".txt", ".data", ".json", ".jsonl"}
SRC = {"file", "encoding", "sep", "table", "sql", "header", "map"}


def need(condition, msg):
    if not condition:
        raise ValueError(msg)


def digest(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda: f.read(1 << 18), b""):
            h.update(b)
    return h.hexdigest()


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def save(p, obj):
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    tmp.replace(p)


def csvout(p, fields, rows):
    with Path(p).open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def dbopen(p):
    db = sqlite3.connect(Path(p).resolve().as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    return db


def quote(s):
    return '"' + s.replace('"', '""') + '"'


def tables(db):
    return [
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]


def read_source(opt):
    p = Path(opt["file"])
    ext = p.suffix.lower()
    need(p.is_file(), f"Source missing: {p}")
    info = {"file": p.name, "bytes": p.stat().st_size, "sha256": digest(p)}
    if ext in DB:
        with closing(dbopen(p)) as db:
            sql = opt.get("sql")
            if not sql:
                t = opt.get("table")
                need(t in tables(db), f"Specify table from {tables(db)} or a SELECT")
                sql = "SELECT * FROM " + quote(t)
            else:
                need(
                    not opt.get("table") and sql.strip().lower().startswith(("select", "with")),
                    "Use table OR one read-only SELECT/WITH",
                )
            cur = db.execute(sql)
            keys = [d[0] for d in cur.description]
            values = cur.fetchall()
            info.update(sql=sql, sqlite=sqlite3.sqlite_version)
    elif ext in (".json", ".jsonl"):
        seq = (
            load(p)
            if ext == ".json"
            else [
                json.loads(line) for line in p.read_text(encoding="utf-8-sig").splitlines() if line.strip()
            ]
        )
        need(
            isinstance(seq, list) and seq and isinstance(seq[0], dict),
            "Provide flat records in a JSON array or JSONL",
        )
        keys = list(seq[0])
        need(
            all(isinstance(r, dict) and set(r) == set(keys) for r in seq), "Inconsistent JSON record fields"
        )
        values = [[r[k] for k in keys] for r in seq]
    else:
        enc = opt.get("encoding", "utf-8-sig")
        sep = opt.get("sep", "\t" if ext == ".tsv" else ",")
        with p.open(encoding=enc, errors="strict", newline="") as f:
            reader = csv.reader(f, delimiter=sep, strict=True)
            keys = opt["header"] if "header" in opt else next(reader, [])
            values = list(reader)
        info.update(encoding=enc, sep=sep)
    need(
        isinstance(keys, list)
        and keys
        and all(isinstance(k, str) and k.strip() for k in keys)
        and len(keys) == len(set(keys)),
        "Blank, non-text or duplicate field names",
    )
    need(values, "No observations")
    rows = []
    for n, r in enumerate(values, 1):
        need(
            len(r) == len(keys),
            f"Record {n}: {len(r)} fields, expected {len(keys)}. Inspect delimiter, blank lines or quoting.",
        )
        need(
            not any(isinstance(v, (bytes, list, dict)) for v in r),
            f"Record {n}: convert nested/binary data explicitly",
        )
        rows.append(dict(zip(keys, r)))
    info.update(columns=keys, n=len(rows), locator="1-based data record in snapshot.jsonl, header excluded")
    return rows, info


def canonical(x, numeric):
    if x is None or (numeric and str(x).strip() == ""):
        return None
    if numeric:
        try:
            n = Decimal(str(x))
            if n.is_finite():
                return n
        except InvalidOperation:
            pass
    return str(x)


def reconcile(left, right, mapping, num, *, numeric=None, protect=()):
    """Normalize typed measures only. Preserve IDs, categories and original discrepancies."""
    need(mapping and len(set(mapping.values())) == len(mapping), "Missing or repeated comparison fields")
    need(
        set(mapping) <= set(left[0]) and set(mapping.values()) <= set(right[0]),
        "Comparison columns absent; verify map",
    )
    measures = set(num).intersection(mapping)
    if numeric is not None:
        need(
            isinstance(numeric, list) and set(numeric) <= set(mapping),
            "check.numeric must list mapped primary fields",
        )
        need(not set(numeric).intersection(protect), "Never normalize group or ID codes as measurements")
        measures.update(numeric)
    inferred = []
    if numeric is None:
        for a, b in mapping.items():
            if (
                a in measures
                or a in protect
                or re.search(r"(^|_)(id|key|code|class|label|index|rowid|category|group)($|_)", a.lower())
            ):
                continue
            vals = [r[a] for r in left] + [r[b] for r in right]
            if (
                any(type(v) in (int, float) for v in vals)
                and not any(isinstance(v, str) and re.match(r"^[+-]?0\d", v.strip()) for v in vals)
                and all(isinstance(canonical(v, True), (Decimal, type(None))) for v in vals)
            ):
                measures.add(a)
                inferred.append(a)

    def index(rows, cols):
        out = defaultdict(list)
        text = Counter()
        for n, r in enumerate(rows, 1):
            out[tuple(canonical(r[b], a in measures) for a, b in zip(mapping, cols))].append(n)
            text[tuple(canonical(r[b], False) for b in cols)] += 1
        return out, text

    ix, tx = index(left, list(mapping))
    iy, ty = index(right, list(mapping.values()))
    a, b = [Counter({k: len(v) for k, v in idx.items()}) for idx in (ix, iy)]

    def delta(x, idx):
        return {
            "rows": sum(x.values()),
            "examples": [
                {
                    "tuple": [None if v is None else str(v) for v in k],
                    "copies": n,
                    "candidate_records": idx[k][:8],
                }
                for k, n in x.most_common(4)
            ],
        }

    return {
        "fields": mapping,
        "numeric": sorted(measures),
        "inferred_numeric": inferred,
        "exact_text_equal": tx == ty,
        "equal": a == b,
        "only_source": delta(a - b, ix),
        "only_check": delta(b - a, iy),
        "rule": "multiset; Decimal for measures, blank numeric = null, other fields exact text; no rounding. Check inferred types.",
    }


def profile(rows):
    stats = {}
    for k in rows[0]:
        s = [str(r[k]).strip() if r[k] is not None else "" for r in rows]
        a = []
        for z in s:
            try:
                if math.isfinite(float(z)):
                    a.append(float(z))
            except (ValueError, OverflowError):
                pass
        stats[k] = {
            "blank_null": s.count(""),
            "distinct": len(set(s)),
            "numeric": len(a),
            "range": [min(a), max(a)] if a else None,
            "examples": list(dict.fromkeys(s))[:3],
        }
    return {
        "records": len(rows),
        "duplicate_excess_retained": len(rows) - len({tuple(r.values()) for r in rows}),
        "fields": stats,
    }


def scan(root):
    root = Path(root)
    need(root.exists(), f"Missing input {root}")
    for p in sorted(root.rglob("*")) if root.is_dir() else [root]:
        if not p.is_file():
            continue
        rec = {"file": str(p), "bytes": p.stat().st_size}
        try:
            if p.name == "case.json":
                case = load(p)
                rec.update(
                    case_id=case.get("case_id"),
                    keys=list(case),
                    output_contract=case.get("output_contract"),
                )
            elif p.suffix.lower() in DB:
                with closing(dbopen(p)) as db:
                    rec["tables"] = {
                        t: {
                            "n": db.execute("SELECT count(*) FROM " + quote(t)).fetchone()[0],
                            "columns": [c[1:3] for c in db.execute("PRAGMA table_info(" + quote(t) + ")")],
                        }
                        for t in tables(db)
                    }
            elif p.suffix.lower() in TABLE and p.stat().st_size <= 16_000_000:
                rec.update(profile(read_source({"file": str(p)})[0]))
        except Exception as e:  # noqa: BLE001 - continue scanning unrelated files
            rec["inspect_manually"] = str(e)
        print(json.dumps(rec, ensure_ascii=False, default=str))

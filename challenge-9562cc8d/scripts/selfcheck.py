"""Local, synthetic reliability exercise. Writes only to a temporary folder."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from audit import contract, verify
from fig import run
from geometry import measure
from sources import digest, load, need, reconcile, save


def basic(path, meta):
    tree = ET.parse(path)
    view = tree.getroot().get("viewBox").split()
    need(path.stat().st_size > 0 and tree.find(".//{*}path") is not None, "blank")
    for v, f in zip(view[2:], ["width_mm", "height_mm"]):
        need(abs(float(v) * 25.4 / 72 - meta[f]) < 0.01, "physical size")


def shift(path, dest, key):
    tree = ET.parse(path)
    group = tree.find(f".//*[@id='{key}']")
    need(group is not None, "no such group: " + key)
    use = group.find(".//{*}use")
    if use is not None:
        use.set("y", str(float(use.get("y")) - 6))
    else:
        line = group.find(".//{*}path")
        need(line is not None, "missing primitive")
        d = line.get("d")
        i = [0]

        def delta(m):
            i[0] += 1
            return str(float(m[0]) - 6) if i[0] % 2 == 0 else m[0]

        line.set("d", re.sub(r"-?(?:\d*\.\d+|\d+)(?:[eE][+-]?\d+)?", delta, d))
    tree.write(dest, encoding="utf8", xml_declaration=True)


def main():
    report = {"control_files": 0, "displaced_files": 0, "basic_alerts": 0, "geometry_alerts": 0}
    with TemporaryDirectory() as tmp:
        w = Path(tmp)
        f = w / "toy.csv"
        f.write_text(
            "id,series,x,y\n01,G,1,2\n02,G,2,3\n03,G,3,4\n04,H,1,6\n05,H,2,7\n06,H,3,8\n", encoding="utf8"
        )
        base = {
            "file": f.name,
            "id": "id",
            "y": "y",
            "group": "series",
            "title": "Synthetic test",
            "source": "toy.csv",
            "purpose": "Compare test series.",
            "units": {"x": "s", "y": "V"},
        }
        for kind, options, targets in [
            ("scatter", {"x": "x"}, ["series-0", "series-1"]),
            ("interval", {"error": "sd"}, ["center-0", "error-1"]),
            ("box", {}, ["median-0", "whisker-1-1"]),
        ]:
            s = dict(base, kind=kind, **options)
            spec = w / (kind + ".json")
            save(spec, s)
            d = w / kind
            run(spec, d)
            need(verify(d)["status"] == "rendered", "Unexpected control warning")
            path = d / "figure.svg"
            m = load(d / "marks.json")
            meta = load(d / "audit.json")["export"]
            basic(path, meta)
            measure(path, s, m, meta)
            report["control_files"] += 1
            for gid in targets:
                dest = w / (gid + ".svg")
                shift(path, dest, gid)
                report["displaced_files"] += 1
                try:
                    basic(dest, meta)
                except ValueError:
                    report["basic_alerts"] += 1
                try:
                    measure(dest, s, m, meta)
                except ValueError as ex:
                    if "SVG position differs" not in str(ex):
                        raise
                    report["geometry_alerts"] += 1
            if kind == "interval":
                need(m[0]["y"] == 3 and m[0]["lo"] == 2 and m[0]["hi"] == 4, "Unexpected sample interval")
                run(d / "recipe.json", w / "replay")
                need(digest(d / "marks.json") == digest(w / "replay" / "marks.json"), "Replay mismatch")
        a = [{"code": "01", "v": ".28"}] * 2
        b = [{"code": "01", "v": 0.28}] * 2

        def same(x, y):
            return reconcile(x, y, {"code": "code", "v": "v"}, ["v"], protect=["code"])["equal"]

        need(
            same(a, b) and not same(a, b[:1]) and not same(a, [{"code": "1", "v": 0.28}] * 2),
            "Numeric/code/count check",
        )
        case = {
            "case_id": "local",
            "output_contract": {"required": ["rows"], "properties": {"rows": {"type": "integer"}}},
        }
        need(contract(case, {"case_id": "local", "rows": "six"})["schema_warnings"], "Contract type check")
    need(report["geometry_alerts"] == report["displaced_files"], "Missed SVG displacement")
    print(json.dumps(report))


if __name__ == "__main__":
    main()

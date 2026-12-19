"""Re-read final SVG coordinates in points, separately from Matplotlib's in-memory artists."""

import base64
import io
import math
import re
from xml.etree import ElementTree as ET

from sources import need


def measure(path, s, marks, meta):
    root = ET.parse(path).getroot()
    nodes = {node.get("id"): node for node in root.iter() if node.get("id")}
    dims = list(map(float, root.get("viewBox").split()))
    for size, mm in zip(dims[2:], ("width_mm", "height_mm")):
        need(abs(size * 25.4 / 72 - meta[mm]) < 0.01, "SVG size differs from specification")

    def element(key):
        if key not in nodes:
            raise LookupError("SVG group not available: " + key)
        return nodes[key]

    def coords(key):
        a = element(key).find(".//{*}path")
        if a is None or a.get("transform"):
            raise LookupError("Unrecognized path in " + key)
        v = [float(z) for z in re.findall(r"-?(?:\d*\.\d+|\d+)(?:[eE][+-]?\d+)?", a.get("d", ""))]
        if not v or len(v) % 2:
            raise LookupError("Unrecognized vertices in " + key)
        return list(zip(v[::2], v[1::2]))

    def uses(key):
        points = element(key).findall(".//{*}use")
        if not points or any(t.get("transform") for t in points):
            raise LookupError("Markers not serialized as x/y uses: " + key)
        return [(float(u.get("x")), float(u.get("y"))) for u in points]

    rect = coords("plot-frame")
    x0, y0 = rect[0]
    x1, y1 = rect[2]
    errors = []

    def xy(x, y):
        def frac(label, z):
            a, b = meta[label + "lim"]
            if s.get(label + "scale") == "log":
                a, b, z = map(math.log10, [a, b, z])
            return (z - a) / (b - a)

        return x0 + (x1 - x0) * frac("x", x), y0 + (y1 - y0) * frac("y", y)

    def compare(pts, wanted, key):
        need(len(pts) == len(wanted), "SVG point count differs at " + key)
        for (x, y), (a, b) in zip(pts, wanted):
            err = max(abs(x - a), abs(y - b))
            need(err <= 0.01, f"SVG position differs by {err:.5g} pt at {key}")
            errors.append(err)

    k = s["kind"]
    if k in ("line", "scatter"):
        groups = list(dict.fromkeys(m["series"] for m in marks))
        for j, g in enumerate(groups):
            expected = [xy(a["x"], a["y"]) for a in marks if a["series"] == g]
            compare(uses(f"series-{j}"), expected, g)
    elif k == "corr":
        import matplotlib as mpl
        from PIL import Image

        n = len(s["columns"])
        el = element("correlation-cells")
        if not el.tag.endswith("image"):
            el = el.find(".//{*}image")
        if el is None:
            raise LookupError("No SVG heatmap bitmap")
        data = el.get("{http://www.w3.org/1999/xlink}href", "")
        if not data.startswith("data:image/png;base64,"):
            raise LookupError("Unexpected heatmap representation")
        image = Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).convert("RGB")
        transform = el.get("transform", "").replace(",", " ")
        if transform.startswith("scale(1 -1)"):
            image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        elif transform:
            raise LookupError("Unrecognized heatmap orientation")
        for m in marks:
            i, j = m["x"], m["y"]
            pixel = image.getpixel((int((i + 0.5) * image.width / n), int((j + 0.5) * image.height / n)))
            rgb = mpl.colormaps["RdBu"]((m["value"] + 1) / 2, bytes=True)[:3]
            need(max(abs(a - int(b)) for a, b in zip(pixel, rgb)) <= 2, "SVG heatmap color mismatch")
        return {
            "cells": len(marks),
            "check": "embedded heatmap pixel centers versus Pearson r, RdBu [-1,1]",
        }
    else:
        for j, a in enumerate(marks):
            x, y = a["x"], a["y"]
            if k == "interval":
                compare(uses(f"center-{j}"), [xy(x, y)], "center")
                if a["lo"] is not None:
                    compare(coords(f"error-{j}"), [xy(x, a["lo"]), xy(x, a["hi"])], "error")
            if k == "box":
                median = coords(f"median-{j}")
                compare([((median[0][0] + median[1][0]) / 2, median[0][1])], [xy(x, y)], "median")
                q = coords(f"box-{j}")
                for i, f in enumerate(("q1", "q3")):
                    compare([((q[0][0] + q[1][0]) / 2, q[2 * i][1])], [xy(x, a[f])], f)
                    side = coords(f"whisker-{j}-{i}")
                    compare([side[-1]], [xy(x, a[("lo", "hi")[i]])], "whisker")
                if a["fliers"]:
                    compare(uses(f"flier-{j}"), [xy(x, v["y"]) for v in a["fliers"]], "fliers")
            if k == "hist":
                x2 = a["right"]
                compare(coords(f"bin-{j}")[:4], [xy(x, 0), xy(x2, 0), xy(x2, y), xy(x, y)], "bar")
    return {"checked_positions": len(errors), "max_error_pt": max(errors), "tolerance_pt": 0.01}

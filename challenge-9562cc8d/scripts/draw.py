"""Headless plotting with post-draw artist and physical output checks."""

import math
import platform
import warnings

import matplotlib as mpl

mpl.use("Agg")
import itertools

import numpy as np
from matplotlib import colors
from matplotlib import dates as mdates
from matplotlib import font_manager as fm
from matplotlib import pyplot as plt
from matplotlib.ft2font import FT2Font
from matplotlib.ticker import FuncFormatter, NullFormatter
from PIL import Image, ImageOps
from sources import need


def shown_ticks(axis):
    lo, hi = sorted(axis.get_view_interval())
    return [
        t.label1
        for t in axis.get_major_ticks()
        if lo <= t.get_loc() <= hi and t.label1.get_visible() and t.label1.get_text()
    ]


def log_ticks(axis):
    axis.set_major_formatter(FuncFormatter(lambda v, pos: format(v, ".8g")))
    axis.set_minor_formatter(NullFormatter())


COLORS = ["#006694", "#C34C12", "#007A5D", "#815294", "#926000", "#364B69"]
MARKERS = ["o", "^", "s", "D", "P", "X"]
LINES = ["-", "--", "-.", ":", (0, (5, 1, 1, 1)), (0, (2, 1, 2, 3))]
INK = "#182F42"


def lab(s, a):
    u = s.get("units", {}).get(a)
    return s.get("labels", {}).get(a, a) + (f" ({u})" if u else "")


def font(s, strings):
    chars = {ord(c) for c in strings if ord(c) > 126}
    choices = (
        [s["font"]]
        if s.get("font")
        else [
            "DejaVu Sans",
            "Noto Sans CJK SC",
            "Source Han Sans SC",
            "Microsoft YaHei",
            "SimHei",
            "WenQuanYi Zen Hei",
            "Arial Unicode MS",
            "Noto Sans CJK JP",
            "SimSun",
        ]
    )
    for name in choices:
        try:
            path = fm.findfont(name, fallback_to_default=False)
        except ValueError:
            continue
        if not chars - set(FT2Font(path).get_charmap()):
            return name
    raise ValueError(
        "Missing glyphs or font. Supply an installed family with coverage or a verified translated label map. Preserve the originals."
    )


def near(a, b, name):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    need(a.shape == b.shape and np.allclose(a, b, rtol=1e-10, atol=1e-12), f"Artist mismatch: {name}")


def render(s, p, dest):
    k = p["kind"]
    gs = p["groups"]
    m = p["marks"]
    zh = s.get("lang") == "zh"
    fields = p["fields"]
    t = (str(s["panel"]) + "   " if "panel" in s else "") + s["title"]
    w, h = float(s.get("width_mm", 178)), float(s.get("height_mm", 133 if k == "corr" else 110))
    dpi = int(s.get("dpi", 360))
    need(
        60 <= w <= 450 and 50 <= h <= 500 and 300 <= dpi <= 1200 and w * h * (dpi / 25.4) ** 2 <= 80000000,
        "Check export dimensions or dpi",
    )
    face = font(
        s,
        t
        + "".join(lab(s, f) for f in fields + [s.get("group", "")])
        + "".join(gs)
        + ("频数" if zh else ""),
    )
    plt.rcdefaults()
    mpl.rcParams.update(
        {
            "font.family": face,
            "font.size": 8.5,
            "axes.labelsize": 9,
            "axes.titlesize": 10.5,
            "xtick.labelsize": 8,
            "ytick.labelsize": 8,
            "legend.fontsize": 8,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.linewidth": 0.7,
            "axes.edgecolor": "#617581",
            "axes.labelcolor": INK,
            "text.color": INK,
            "xtick.color": INK,
            "ytick.color": INK,
            "axes.unicode_minus": False,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "path",
            "svg.hashsalt": "science-chart",
            "savefig.facecolor": "white",
            "text.parse_math": False,
            "path.simplify": False,
        }
    )
    fig = plt.figure(figsize=(w / 25.4, h / 25.4), dpi=120, constrained_layout=True)
    legend = k in ("scatter", "line") and "group" in s
    if legend:
        maxlen = max(map(len, gs))
        ncol = max(1, min(len(gs), int(w / (maxlen * 1.65 + 23))))
        frac = (math.ceil(len(gs) / ncol) * 5.5 + 6) / h
        grid = fig.add_gridspec(2, 1, height_ratios=(max(0.45, 1 - frac), frac))
        ax = fig.add_subplot(grid[0])
        legax = fig.add_subplot(grid[1])
        legax.axis("off")
    else:
        ax = fig.add_subplot(111)
    title = ax.set_title(t, loc="left", pad=10, fontweight="bold", color=INK)
    ax.patch.set_gid("plot-frame")
    ax.set_axisbelow(True)
    if k != "corr":
        ax.grid(axis="y", linewidth=0.5, color="#D9E1E6")
    acks = []
    enc = {}
    xlab = ylab = ""
    checks = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        if k in ("scatter", "line"):
            xlab, ylab = lab(s, s["x"]), lab(s, s["y"])
            if s.get("xscale") == "date":
                loc = mdates.AutoDateLocator(minticks=3, maxticks=6)
                ax.xaxis.set_major_locator(loc)
                ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
            if s.get("xscale") == "log":
                ax.set_xscale("log", base=10)
                log_ticks(ax.xaxis)
                xlab += " [log10]"
            if s.get("yscale") == "log":
                ax.set_yscale("log", base=10)
                log_ticks(ax.yaxis)
                ylab += " [log10]"
            handles = []
            tags = []
            for i, g in enumerate(gs):
                part = [r for r in m if r["series"] == g]
                x, y = [r["x"] for r in part], [r["y"] for r in part]
                c, b = COLORS[i], MARKERS[i]
                label = f"{g} (n={len(x)})"
                tags.append(label)
                enc[g] = {"color": c, "marker": b, "n": len(x)}
                if k == "scatter":
                    a = ax.scatter(
                        x,
                        y,
                        marker=b,
                        s=15 if len(m) > 400 else 23,
                        facecolors=c,
                        alpha=0.52 if len(m) > 400 else 0.78,
                        edgecolors="white",
                        linewidths=0.32,
                        label=label,
                    )
                    near(a.get_offsets(), np.column_stack([x, y]), g)
                    near(a.get_facecolors()[0, :3], colors.to_rgb(c), "group color")
                else:
                    (a,) = ax.plot(
                        x,
                        y,
                        color=c,
                        marker=b,
                        linestyle=LINES[i],
                        markersize=4,
                        linewidth=1.25,
                        label=label,
                    )
                    near(a.get_xydata(), np.column_stack([x, y]), g)
                    need(a.get_marker() == b and a.get_color() == c, "Wrong line encoding")
                a.set_gid(f"series-{i}")
                handles.append(a)
            if legend:
                lg = legax.legend(
                    handles=handles,
                    loc="center",
                    ncol=ncol,
                    frameon=False,
                    handlelength=1.8,
                    columnspacing=1.2,
                    title=lab(s, s["group"]),
                    title_fontsize=8,
                )
                need([z.get_text() for z in lg.get_texts()] == tags, "Legend mismatch")
            ax.margins(x=0.065, y=0.095)
            checks.append("series, point coordinates and encoding")
        elif k in ("interval", "box"):
            xlab, ylab = lab(s, s["group"]), lab(s, s["y"])
            for i, a in enumerate(m):
                enc[a["series"]] = {"position": i, "n": a["n"]}
                if k == "box":
                    stats = {
                        "med": a["y"],
                        "q1": a["q1"],
                        "q3": a["q3"],
                        "whislo": a["lo"],
                        "whishi": a["hi"],
                        "fliers": [r["y"] for r in a["fliers"]],
                    }
                    artists = ax.bxp(
                        [stats],
                        positions=[i],
                        manage_ticks=False,
                        widths=0.48,
                        patch_artist=True,
                        boxprops={"facecolor": "#C6E2EA", "edgecolor": COLORS[0], "linewidth": 0.9},
                        whiskerprops={"color": INK, "linewidth": 0.8},
                        capprops={"color": INK, "linewidth": 0.8},
                        medianprops={"color": INK, "linewidth": 1.55},
                        flierprops={
                            "marker": "o",
                            "markersize": 3.4,
                            "markeredgewidth": 0.8,
                            "markeredgecolor": COLORS[1],
                        },
                    )
                    for obj, name in (("medians", "median"), ("boxes", "box"), ("fliers", "flier")):
                        artists[obj][0].set_gid(f"{name}-{i}")
                    for j, whisker in enumerate(artists["whiskers"]):
                        whisker.set_gid(f"whisker-{i}-{j}")
                    near(artists["medians"][0].get_ydata(), [a["y"]] * 2, "median")
                    near([z.get_ydata()[-1] for z in artists["whiskers"]], [a["lo"], a["hi"]], "whiskers")
                    near(artists["fliers"][0].get_ydata(), stats["fliers"], "outliers")
                    near(
                        np.unique(artists["boxes"][0].get_path().vertices[:, 1]),
                        np.unique([a["q1"], a["q3"]]),
                        "box",
                    )
                else:
                    err = None if a["lo"] is None else [[a["y"] - a["lo"]], [a["hi"] - a["y"]]]
                    center, _caps, bars = ax.errorbar(
                        i,
                        a["y"],
                        yerr=err,
                        fmt="o",
                        markersize=5.4,
                        capsize=4,
                        color=COLORS[0],
                        markeredgecolor="white",
                        markeredgewidth=0.65,
                        elinewidth=1.2,
                        ecolor=INK,
                    )
                    center.set_gid(f"center-{i}")
                    if bars:
                        bars[0].set_gid(f"error-{i}")
                    near(center.get_xydata(), [[i, a["y"]]], "estimate")
                    if err is not None:
                        near(bars[0].get_segments()[0], [[i, a["lo"]], [i, a["hi"]]], "interval")
            tags = [f"{g}\n(n={a['n']})" for g, a in zip(gs, m)]
            ax.set_xticks(range(len(gs)), tags)
            ax.set_xlim(-0.65, len(gs) - 0.35)
            ax.margins(y=0.15)
            checks.append(
                "group summaries and interval endpoints"
                if k == "interval"
                else "medians, hinges, whiskers and fliers"
            )
        elif k == "hist":
            xlab, ylab = lab(s, s["x"]), "频数" if zh else "Count"
            for j, a in enumerate(m):
                bar = ax.bar(
                    a["x"],
                    a["y"],
                    width=a["right"] - a["x"],
                    align="edge",
                    facecolor=COLORS[0],
                    edgecolor="white",
                    linewidth=0.45,
                )[0]
                bar.set_gid(f"bin-{j}")
                near(
                    [bar.get_x(), bar.get_x() + bar.get_width(), bar.get_height(), bar.get_y()],
                    [a["x"], a["right"], a["y"], 0],
                    "bin",
                )
            ax.set_ylim(bottom=0)
            ax.yaxis.get_major_locator().set_params(integer=True)
            checks.append("bin edges, counts, zero baseline")
        else:
            n = len(fields)
            val = np.asarray([a["value"] for a in m]).reshape(n, n)
            im = ax.imshow(val, cmap="RdBu", vmin=-1, vmax=1, interpolation="nearest")
            im.set_gid("correlation-cells")
            near(im.get_array(), val, "Pearson matrix")
            near(im.get_clim(), [-1, 1], "color scale")
            cbar = fig.colorbar(
                im, ax=ax, shrink=0.84, pad=0.055, ticks=[-1, -0.5, 0, 0.5, 1], label="Pearson r"
            )
            labs = [s.get("labels", {}).get(f, f) for f in fields]
            ax.set_xticks(range(n), labs, rotation=45, ha="right", rotation_mode="anchor")
            ax.set_yticks(range(n), labs)
            for a in m:
                v = a["value"]
                ax.text(
                    a["x"],
                    a["y"],
                    f"{v:.2f}" if n <= 8 else f"{v:.1f}",
                    color="white" if abs(v) > 0.63 else "#101C25",
                    fontsize=7.5,
                    va="center",
                    ha="center",
                )
            checks.append("Pearson r and centered scale [-1,1]")
        ax.set_xlabel(xlab, labelpad=6)
        ax.set_ylabel(ylab, labelpad=6)
        for u, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
            if s.get(u + "scale") == "log":
                lo, hi = sorted(axis.get_view_interval())
                if sum(lo <= v <= hi for v in axis.get_majorticklocs()) < 2:
                    labels = np.geomspace(lo, hi, 6)[1:-1]
                    axis.set_ticks(labels, labels=[f"{v:.4g}" for v in labels])
        fig.canvas.draw()
        need(ax.get_xlabel() == xlab and ax.get_ylabel() == ylab, "Axis text mismatch")
        for axis in ("x", "y"):
            expect = s.get(axis + "scale", "linear")
            need(
                getattr(ax, "get_" + axis + "scale")() == ("linear" if expect == "date" else expect),
                "Scale mismatch",
            )
        renderer = fig.canvas.get_renderer()
        axes = [ax] + ([cbar.ax] if k == "corr" else [])
        visible = []
        for axis in axes:
            visible.extend([axis.title, axis.xaxis.label, axis.yaxis.label, *axis.texts])
            for u in (axis.xaxis, axis.yaxis):
                visible.extend([u.get_offset_text(), *shown_ticks(u)])
        visible.append(title)
        if legend:
            visible.extend([lg.get_title(), *lg.get_texts()])
        visible = [z for z in visible if z.get_visible() and z.get_text().strip()]

        def bbox(z):
            return z.get_window_extent(renderer)

        for z in visible:
            b = bbox(z)
            if b.x0 < -0.5 or b.x1 > fig.bbox.width + 0.5 or b.y0 < -0.5 or b.y1 > fig.bbox.height + 0.5:
                acks.append("Inspect clipping: " + z.get_text()[:60])
        if legend and (
            bbox(lg).x0 < 0
            or bbox(lg).x1 > fig.bbox.width
            or bbox(lg).y0 < 0
            or bbox(lg).y1 > fig.bbox.height
        ):
            acks.append("Legend outside canvas")
        for ticks in (shown_ticks(ax.xaxis), shown_ticks(ax.yaxis)):
            rect = [bbox(z) for z in ticks if z.get_visible() and z.get_text()]
            if k != "corr" and any(a.overlaps(b) for a, b in itertools.pairwise(rect)):
                acks.append("Overlapping tick labels")
        widthpt = ax.get_window_extent().width / fig.dpi * 72
        if k == "corr" and widthpt / len(fields) < 20:
            acks.append("Crowded matrix values; enlarge or split")
        info = {
            "checks": checks,
            "encoding": enc,
            "font": face,
            "min_pt": min([z.get_fontsize() for z in visible] or [0]),
            "labels": [xlab, ylab],
            "xlim": list(map(float, ax.get_xlim())),
            "ylim": list(map(float, ax.get_ylim())),
            "ticks": [
                [t.get_text() for t in labels] for labels in (shown_ticks(ax.xaxis), shown_ticks(ax.yaxis))
            ],
            "scales": [s.get("xscale", "linear"), s.get("yscale", "linear")],
            "width_mm": w,
            "height_mm": h,
            "dpi": dpi,
            "python": platform.python_version(),
            "matplotlib": mpl.__version__,
            "numpy": np.__version__,
        }
        for ext in ("png", "pdf", "svg"):
            md = {"pdf": {"CreationDate": None, "ModDate": None}, "svg": {"Date": None}, "png": {}}[ext]
            fig.savefig(dest / ("figure." + ext), dpi=dpi, metadata=md)
        plt.close(fig)
        for z in caught:
            if issubclass(z.category, UserWarning):
                acks.append(str(z.message)[:140])
    with Image.open(dest / "figure.png") as img:
        img.load()
        info["pixels"] = list(img.size)
        info["png_dpi"] = list(img.info.get("dpi", []))
        need(
            all(abs(x - y / 25.4 * dpi) < 1.1 for x, y in zip(img.size, (w, h)))
            and min(info["png_dpi"] or [0]) >= 299.9,
            "PNG dimensions/density",
        )
        gray = ImageOps.grayscale(img.convert("RGB"))
        need(gray.getextrema()[0] < 200, "Empty raster")
        gray.thumbnail((1040, 1040))
        gray.save(dest / "gray.png")
    pdf = (dest / "figure.pdf").read_bytes()
    info["pdf_embedded_font_detected"] = b"/FontFile2" in pdf or b"/FontFile3" in pdf
    if not info["pdf_embedded_font_detected"] or b"/Subtype /Type3" in pdf:
        acks.append("Check embedded PDF fonts")
    from geometry import measure

    try:
        info["svg"] = measure(dest / "figure.svg", s, m, info)
    except LookupError as ex:
        acks.append("Inspect SVG manually: " + str(ex))
    info["review"] = list(dict.fromkeys(acks))
    return info

"""Render the three Section II.B charts from one selected observation per design."""

from argparse import ArgumentParser
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import matplotlib
matplotlib.use("Agg")

from fontTools.ttLib import TTFont  # noqa: E402
from matplotlib import font_manager, pyplot as plt  # noqa: E402
from matplotlib.ticker import PercentFormatter  # noqa: E402

from quantitative_data import EAF, GRAPH, HYBRID, RETRIEVAL, point  # noqa: E402
from quantitative_figures import _bounds, _group  # noqa: E402
from quantitative_style import FAMILY_COLORS, configure  # noqa: E402
from selected_observations import load_selected  # noqa: E402

HERE = Path(__file__).resolve().parent
SECTION = HERE / "sections/evaluate-results"
DATA = HERE / "quantitative/data/quantitative.json"
FONTS = HERE.parents[1] / "web/src/styles/fonts"
FEATURED = {"extractor-v1": "Baseline", HYBRID: "Hybrid", RETRIEVAL[2]: "Dense RAG"}
FAMILIES = (
    "Single-pass", "Prompt Chaining", "Parallelization & Multi-Agent Collaboration",
    "Reflection", "Knowledge Retrieval",
)

# Offsets in display points leave the original data positions intact.
LABEL_OFFSETS = {
    "cost": {
        1: (6, 17, "left"), 2: (-8, -17, "right"), 3: (11, 3, "left"),
        4: (-10, -12, "right"), 5: (12, 0, "left"), 6: (-25, 26, "right"),
        7: (8, -14, "left"), 8: (23, -15, "left"), 9: (11, 17, "left"),
        11: (-11, -18, "right"), 12: (-36, 3, "right"), 13: (16, 26, "left"),
        14: (18, 5, "left"),
    },
    "latency": {
        1: (4, 17, "left"), 2: (-6, -15, "right"), 3: (11, 2, "left"),
        4: (-12, -10, "right"), 5: (-8, -9, "right"), 6: (-10, 27, "right"),
        7: (12, -11, "left"), 9: (25, -16, "left"),
        11: (0, -24, "center"), 12: (-25, 10, "right"), 13: (17, 20, "left"),
        14: (-12, -14, "right"),
    },
}
POSTER_LABEL_OFFSETS = {
    "cost": {6: (-22, -18, "right"), 12: (-29, 24, "right"),
             13: (36, 8, "left"), 14: (12, 24, "left")},
    "latency": {5: (11, 4, "left"), 6: (17, 24, "left"), 12: (-22, 7, "right")},
}


def load_data():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    if data["m1_sha256"] != sha256((HERE / "data/poster.json").read_bytes()).hexdigest():
        raise ValueError("The quantitative projection does not match the canonical M1/M2 extract.")
    return data


def design_rows(data):
    return list(enumerate(_group(data["architecture"]["designs"]), 1))


def poster_design_rows(selection):
    return list(enumerate(_group(selection["designs"]), 1))


def paired_u8(data):
    arms = {row["arm"]: row for row in data["live_u8"]["successful_pair"]}
    standard, dense = arms["standard"], arms["dense"]
    for key in ("source_count", "adjudicated_reference", "adjudicated_recovered", "reference_citations"):
        if standard[key] != dense[key]:
            raise ValueError(f"The live U8 comparison differs by arm for {key}.")
    if not all(row["completed"] and row["packet"] == "comparison-v2" for row in (standard, dense)):
        raise ValueError("Expected the settled revised U8 comparison.")
    return standard, dense


def print_style(directory):
    configure()
    tokens = (HERE / "design-exploration/tokens.css").read_text(encoding="utf-8")
    colors = dict(re.findall(r"--([\w-]+):\s*(#[\da-fA-F]{6});", tokens))
    declarations = []
    for weight in (400, 600):
        source = FONTS / f"public-sans-latin-{weight}-normal.woff2"
        target = directory / f"public-sans-{weight}.ttf"
        with TTFont(source) as font:
            font.flavor = None
            font.save(target)
        font_manager.fontManager.addfont(target)
        encoded = b64encode(source.read_bytes()).decode("ascii")
        declarations.append(f"@font-face{{font-family:'Public Sans Thin';font-weight:{weight};"
                            f"src:url(data:font/woff2;base64,{encoded}) format('woff2')}}")
    matplotlib.rcParams.update({
        "font.family": ["Public Sans Thin", "DejaVu Sans"], "font.size": 16, "axes.labelsize": 16,
        "text.color": colors["ink"], "axes.labelcolor": colors["ink"], "axes.edgecolor": colors["rule"],
        "xtick.color": colors["muted"], "ytick.color": colors["muted"], "grid.color": colors["rule"],
        "svg.hashsalt": "pcg-ii-b-editorial-v1",
    })
    return colors, "\n".join(declarations)


def score_label(lower, upper):
    return f"{lower:.1%}" if lower == upper else f"{lower * 100:.1f}–{upper * 100:.1f}%"


def quality_chart(rows, colors):
    width, height = 427, 114
    fig = plt.figure(figsize=(width / 25.4, height / 25.4))
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, width), ylim=(height, 0))
    ax.set_axis_off()
    headings = ((1, "Agent Design"), (145, "Evidence-Adjusted F1"), (264, "Graph F1"), (398, "Graphs"))
    for x, label in headings:
        ax.text(x, 4.7, label, fontsize=19, weight="semibold", color=colors["forest"], va="center")
    bar_width = 81
    for x in (145, 264):
        for fraction in (0, .5, 1):
            tick = x + fraction * bar_width
            ax.vlines(tick, 9, 96, lw=.65, color=colors["rule"])
            ax.text(tick, 100.5, f"{fraction:.0%}", fontsize=14.5, color=colors["muted"], ha="center")
    previous = rows[0][1]["family"]
    y = 10.7
    for index, row in rows:
        family = row["family"]
        if family != previous:
            ax.hlines(y - 2.4, 0, 426, lw=.7, color=colors["rule"])
            y += 1.6
        color = FAMILY_COLORS[family]
        ax.text(1, y, f"{index:02d}", fontsize=15.5, weight="semibold", color=color, va="center")
        ax.text(11, y, row["label"], fontsize=16.5, weight="semibold" if row["design_id"] in FEATURED else "normal",
                va="center")
        ax.text(411, y, f"{row['published']}/{row['qualified_conditions']}", fontsize=15.5,
                ha="center", va="center", color=colors["muted"])
        for metric, x, alpha in ((EAF, 145, 1), (GRAPH, 264, .62)):
            bounds = row["scores"].get(metric)
            if bounds is None:
                ax.text(x + 4, y, "Unavailable", fontsize=15, color=colors["muted"], va="center")
                continue
            lower, upper = bounds["lower"], bounds["upper"]
            ax.barh(y, lower * bar_width, height=2.7, left=x, color=color, alpha=alpha)
            if upper > lower:
                _bounds(ax, y, {"lower": x + lower * bar_width, "upper": x + upper * bar_width}, color, marker="")
            ax.text(x + bar_width + 5, y, score_label(lower, upper), fontsize=15, va="center")
        previous = family
        y += 5.9
    for x, label, color in zip((1, 53, 121, 270, 332), FAMILIES, FAMILY_COLORS.values(), strict=True):
        ax.hlines(109.2, x, x + 7, color=color, lw=5)
        ax.text(x + 9, 109.2, label, fontsize=14.1, va="center")
    return fig


def _tradeoff_point(ax, row, x, y):
    color = FAMILY_COLORS[row["family"]]
    x_low, x_high = x["lower"], x["upper"]
    y_low, y_high = y["lower"], y["upper"]
    center_y = (y_low + y_high) / 2
    center_x = x_low if x_high is None else (x_low + x_high) / 2
    if x_high is None:
        ax.annotate("", (x_low + .027, center_y), (x_low, center_y),
                    arrowprops={"arrowstyle": "-|>", "color": color, "lw": 1.5})
        ax.plot(x_low, center_y, color=color, marker="|", ms=8)
    elif x_high > x_low:
        ax.hlines(center_y, x_low, x_high, color=color, lw=1.15)
        ax.plot((x_low, x_high), (center_y, center_y), color=color, marker="|", ls="none", ms=7)
    else:
        marker = "D" if row["design_id"] in FEATURED else "o"
        _bounds(ax, center_y, x, color, marker=marker)
    _bounds(ax, center_x, y, color, vertical=True, marker="", zorder=3)
    return center_x, center_y, color


def tradeoff_chart(rows, basis, *, larger_labels=False):
    height = 72 if larger_labels else 68
    fig = plt.figure(figsize=(350 / 25.4, height / 25.4))
    ax = fig.add_axes((.096, .228, .888, .718))
    cost = basis == "cost"
    xlabel = "Provider cost (USD / benchmark run)" if cost else "Reconstructed runtime (seconds / benchmark run)"
    ax.set(xlim=(0, .29) if cost else (0, 450), ylim=(.30, 1),
           xlabel=xlabel,
           ylabel="Evidence-Adjusted F1")
    ax.set_xticks([0, .05, .1, .15, .2, .25] if cost else [0, 100, 200, 300, 400])
    if cost:
        ax.set_xticklabels(["$0", "$0.05", "$0.10", "$0.15", "$0.20", "$0.25"])
    ax.set_yticks([.3, .5, .7, .9, 1])
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.tick_params(length=0, pad=5, labelsize=17 if larger_labels else 15)
    if larger_labels:
        ax.xaxis.label.set_size(18)
        ax.yaxis.label.set_size(18)
        ax.yaxis.set_label_coords(-.064, .44)
    label_offsets = LABEL_OFFSETS[basis]
    if larger_labels:
        label_offsets = label_offsets | POSTER_LABEL_OFFSETS[basis]
    ax.grid(axis="y", alpha=.8)
    for index, row in rows:
        x = row["cache_aware_cost"] if cost else point(row["reconstructed_seconds"])
        y = row["scores"].get(EAF)
        if x["lower"] is None or y is None:
            continue
        anchor_x, anchor_y, color = _tradeoff_point(ax, row, x, y)
        dx, dy, align = label_offsets[index]
        featured = FEATURED.get(row["design_id"])
        label = f"{index:02d} {featured}" if featured else f"{index:02d}"
        label_size = (17 if featured else 16) if larger_labels else (15 if featured else 13.7)
        ax.annotate(label, (anchor_x, anchor_y), xytext=(dx, dy), textcoords="offset points",
                    ha=align, va="center", color=color, fontsize=label_size, weight="semibold",
                    bbox={"facecolor": "white", "pad": .6, "edgecolor": "none"},
                    arrowprops={"arrowstyle": "-", "color": color, "linewidth": .7, "shrinkB": 3})
    return fig


def save_svg(fig, target, fonts):
    fig.savefig(target, format="svg", transparent=True, metadata={"Date": None})
    content = target.read_text(encoding="utf-8").replace(" \n", "\n").replace(
        "  <defs>", f'  <defs>\n    <style type="text/css">{fonts}\ntext{{font-variant-ligatures:none}}</style>', 1)
    target.write_text(content, encoding="utf-8")
    plt.close(fig)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=SECTION / "figures")
    parser.add_argument("--poster-scatter", action="store_true", help="Render the two larger-label A0 scatter plots.")
    args = parser.parse_args()
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    rows = poster_design_rows(load_selected())
    with TemporaryDirectory() as temp:
        colors, fonts = print_style(Path(temp))
        if not args.poster_scatter:
            save_svg(quality_chart(rows, colors), output / "architecture-quality.svg", fonts)
        for basis in ("cost", "latency"):
            figure = tradeoff_chart(rows, basis, larger_labels=args.poster_scatter)
            save_svg(figure, output / f"evidence-f1-vs-{basis}.svg", fonts)


if __name__ == "__main__":
    main()

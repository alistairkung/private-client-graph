"""Render the standalone Editorial lanes figures used in Section II.A."""

from argparse import ArgumentParser
from base64 import b64encode
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from draw_methodology import CASE_AGENTS, SVG, element, excerpt

HERE = Path(__file__).resolve().parent
POSTER = HERE.parents[1]
WEB = HERE.parents[3] / "web"


def palette():
    tokens = json.loads((POSTER / "diagrams/diagram-tokens.json").read_text(encoding="utf-8"))
    poster = (POSTER / "design-exploration/tokens.css").read_text(encoding="utf-8")
    workspace = (WEB / "src/styles/workspace.css").read_text(encoding="utf-8")
    colors = dict(re.findall(r"--([\w-]+):\s*(#[\da-fA-F]{6});", poster + workspace))
    roles = tokens["poster_colors"] | tokens["workspace_colors"]
    return {role: colors[key] for role, key in roles.items()} | tokens["accent_colors"]


def embedded_fonts():
    declarations = []
    for weight in (400, 600):
        source = WEB / f"src/styles/fonts/public-sans-latin-{weight}-normal.woff2"
        encoded = b64encode(source.read_bytes()).decode("ascii")
        declarations.append(f"@font-face{{font-family:'Public Sans';font-weight:{weight};"
                            f"src:url(data:font/woff2;base64,{encoded}) format('woff2')}}")
    return "\n".join(declarations)


class Figure:
    def __init__(self, width, height, title, description, colors, fonts):
        self.colors = colors
        self.root = ET.Element(f"{{{SVG}}}svg", {
            "viewBox": f"0 0 {width} {height}", "width": str(width), "height": str(height),
            "role": "img", "aria-labelledby": "title description",
        })
        element(self.root, "title", id="title").text = title
        element(self.root, "desc", id="description").text = description
        defs = element(self.root, "defs")
        element(defs, "style").text = fonts
        for tone in ("isolation", "workspace_action"):
            marker = element(defs, "marker", id=f"arrow-{tone}", viewBox="0 0 10 10",
                             refX=9, refY=5, orient="auto", markerWidth=4.4, markerHeight=4.4)
            element(marker, "path", d="M0 0 L10 5 L0 10 Z", fill=colors[tone])

    def text(self, x, y, words, *, size=17, weight=400, tone="ink", anchor="start"):
        element(self.root, "text", x=x, y=y, fill=self.colors[tone], text_anchor=anchor,
                font_family="Public Sans, Arial, sans-serif", font_size=size, font_weight=weight).text = str(words)

    def rect(self, x, y, width, height, *, fill="workspace_paper", border="rule", radius=6):
        element(self.root, "rect", x=x, y=y, width=width, height=height, rx=radius,
                fill=self.colors[fill], stroke=self.colors[border], stroke_width=1.25)

    def route(self, d, *, tone="isolation", arrow=False, width=1.65):
        attributes = {"marker_end": f"url(#arrow-{tone})"} if arrow else {}
        element(self.root, "path", d=d, fill="none", stroke=self.colors[tone], stroke_width=width,
                stroke_linecap="round", stroke_linejoin="round", **attributes)

    def agent(self, x, y, role, *, size=26, seat=None):
        independent = role in ("reviewers", "evidence")
        tone = "qualification" if independent else "workspace_action"
        fill = "qualification_fill" if independent else "workspace_band"
        self.rect(x - size / 2, y, size, size, fill=fill, border=tone, radius=4)
        glyph_scale = (size - 9) / 24
        glyph_x = x - 12 * glyph_scale
        glyph_y = y + 4.5
        element(self.root, "path", d=CASE_AGENTS[role][2], fill="none", stroke=self.colors[tone],
                transform=f"translate({glyph_x} {glyph_y}) scale({glyph_scale})", stroke_width=1.65,
                stroke_linecap="round", stroke_linejoin="round", aria_hidden="true")
        if seat is not None:
            self.text(x + size / 2 + 7, y + size - 5, seat, size=14, tone=tone)


def proof_figure(reference, colors, fonts):
    proof = reference["proof"]
    statement, attendance = proof["members"]
    first, _, second = proof["edge"]
    figure = Figure(1066, 202, "A correct relationship can still lack proof",
                    "Benchmark v4 B1. Two verbatim excerpts identify the speaker and establish parentage. "
                    "The three illustrative attachments all recover the correct edge.", colors, fonts)
    for x, letter, member, title, reference_prefix, quote_prefix in (
        (1, "A", statement, "Relayed family statement", "Conversation reference:", first),
        (545, "B", attendance, "Attendance record", "Reference:", "Current full name:"),
    ):
        figure.rect(x, 1, 520, 55)
        figure.rect(x + 10, 6, 20, 17, fill="workspace_band", radius=3)
        figure.text(x + 20, 19, letter, size=13, weight=600, tone="workspace_action", anchor="middle")
        figure.text(x + 39, 19, title, weight=600, tone="workspace_action")
        figure.text(x + 11, 36, f"“{excerpt(member, reference_prefix)}”", size=15.5, tone="retrieval")
        figure.text(x + 11, 51, f"“{excerpt(member, quote_prefix)}”", size=16.5)
    figure.route("M175 56 V64 H891 V56", tone="workspace_action")
    figure.route("M533 64 V80", tone="workspace_action", arrow=True)
    figure.text(546, 76, "Same conversation reference", size=14.5, tone="isolation")
    figure.rect(1, 81, 1064, 21, fill="workspace_action", border="workspace_action")
    figure.text(12, 97, f"{first} is {second}’s parent", size=17.5, weight=600, tone="paper")
    figure.text(1054, 97, "Both Sources required", size=15, tone="paper", anchor="end")

    for x, label, attached in (
        (1, "No Evidence", ()), (361, "Partial Evidence", ("A",)), (721, "Complete Evidence", ("A", "B")),
    ):
        complete = len(attached) == 2
        figure.rect(x, 107, 344, 29, fill="qualification_fill" if complete else "workspace_paper", radius=4)
        figure.text(x + 11, 127, label, size=17, weight=600)
        for position, letter in enumerate(("A", "B")):
            included = letter in attached
            badge = x + 205 + position * 29
            figure.rect(badge, 113, 20, 17, fill="workspace_action" if included else "paper",
                        border="workspace_action" if included else "rule", radius=3)
            figure.text(badge + 10, 126, letter if included else "–", size=14, anchor="middle",
                        tone="paper" if included else "isolation")
        figure.text(x + 333, 127, "U +0" if complete else "U +1", size=15, anchor="end", tone="isolation")

    figure.route("M1 143 H1065", tone="rule", width=1.25)
    figure.text(1, 173, "Evidence-Adjusted F1 =", size=24, weight=600, tone="forest")
    figure.text(459, 161, "2TP", size=20, weight=600, anchor="middle")
    figure.route("M355 166 H563", tone="ink", width=1.35)
    figure.text(459, 186, "2TP + FP + FN + αU", size=19, anchor="middle")
    q = reference["qualified"]
    figure.text(590, 173, f"α = {q['formal_targets']}/{q['expected_relationships']}", size=22, weight=600, tone="forest")
    figure.text(1, 199, "U counts recovered formal targets without a complete approved proof route.",
                size=15.5, tone="isolation")
    return figure


def case_figure(colors, fonts):
    figure = Figure(450, 199, "Independent Case qualification",
                    "Benchmark v5 five-seat development profile. A Matter Designer commissions Source Authors. "
                    "Five independent blind reviewers vote per relationship on the frozen Sources. One independent "
                    "Evidence Adjudicator follows the vote. Deterministic admission checks precede publication.",
                    colors, fonts)
    center = 225
    seats = (43, 134, 225, 316, 407)
    figure.route("M168 14 H211", arrow=True)
    figure.route("M225 27 V33", arrow=True)
    figure.route("M225 54 V62 M43 62 H407", tone="workspace_action")
    figure.route("M43 109 H407", tone="workspace_action")
    figure.route("M225 109 V117", tone="workspace_action", arrow=True)
    for seat, x in enumerate(seats, 1):
        figure.route(f"M{x} 62 V72", tone="workspace_action", arrow=True)
        figure.route(f"M{x} 99 V109", tone="workspace_action")
        figure.agent(x, 72, "reviewers", size=27, seat=seat)
    for flow in ("M225 140 V147", "M225 173 V180"):
        figure.route(flow, tone="workspace_action", arrow=True)
    figure.agent(154, 1, "designer")
    figure.agent(center, 1, "authors")
    figure.rect(100, 33, 250, 21)
    figure.text(center, 49, "Frozen Sources", weight=600, anchor="middle")
    figure.rect(74, 117, 302, 23, fill="workspace_paper", border="workspace_action")
    figure.text(center, 134, "Majority vote · ≥3 of 5", size=16, weight=600, anchor="middle")
    figure.agent(center, 147, "evidence")
    figure.rect(74, 180, 302, 18, fill="workspace_action", border="workspace_action")
    figure.text(center, 194, "Qualified ground truth", size=15.5, weight=600, tone="paper", anchor="middle")
    return figure


def case_key(colors, fonts):
    figure = Figure(305, 185, "Case qualification agent key",
                    "Matter Designer, Source Authors, Blind Reviewers and Evidence Adjudicator.",
                    colors, fonts)
    roles = (
        ("designer", ("Plans the history and briefs",)),
        ("authors", ("Draft participant documents",)),
        ("reviewers", ("Read independently", "with intended answers withheld")),
        ("evidence", ("Qualifies proof routes",)),
    )
    for y, (role, details) in zip((2, 41, 80, 133), roles, strict=True):
        figure.agent(14, y, role, size=24)
        figure.text(35, y + 13, CASE_AGENTS[role][0], size=17, weight=600)
        for offset, line in enumerate(details):
            figure.text(35, y + 31 + 14 * offset, line, size=14.5, tone="isolation")
    figure.route("M2 170 H303", tone="rule", width=1.25)
    figure.text(2, 183, "Parallelization · Multi-Agent Collaboration", size=13.5, tone="workspace_action")
    return figure


def population_figure(reference, colors, fonts):
    q, u8 = reference["qualified"], reference["u8"]
    arms = " and ".join(reference["arms"])
    figure = Figure(1900, 43, "Benchmark v4 population",
                    "Formal proof targets are a subset of expected relationships. The two matched arms reuse "
                    "the same roster. The separately reported U8 challenge lies outside formal scoring.",
                    colors, fonts)
    figure.rect(630, 1, 436, 41, fill="qualification_fill", border="qualification_fill", radius=5)
    for x, value, label in (
        (1, q["histories"], "Independent histories"),
        (217, q["conditions"], "Qualified Conditions"),
        (418, q["expected_relationships"], "Expected relationships"),
        (645, q["formal_targets"], "Formal proof targets"),
        (852, q["multi_source_targets"], "Multi-Source targets"),
    ):
        figure.text(x, 24, value, size=24, weight=600, tone="forest")
        figure.text(x, 39, label, size=15.5)
    figure.route("M1091 2 V41 M1460 2 V41", tone="rule", width=1.25)
    figure.text(1113, 19, f"Matched arms {arms}", size=19, weight=600, tone="forest")
    figure.text(1113, 39, "Same frozen roster", size=16, tone="isolation")
    figure.text(1483, 19, f"U8 challenge · {u8['sources']} Sources", size=19, weight=600, tone="forest")
    figure.text(1483, 39, "Separate from formal proof scoring", size=16, tone="isolation")
    return figure


def method_figure(colors, fonts):
    figure = Figure(1900, 85, "Human-led evaluation-driven development",
                    "Researchers set success criteria, qualify and freeze the benchmark, run a baseline, "
                    "change the architecture, and compare against its control. Reflection informs the next "
                    "intervention and adversarial testing for later benchmark versions.", colors, fonts)
    for x in (426, 915, 1404):
        figure.route(f"M{x} 18 H{x + 44}", arrow=True)
    blocks = (
        (1, "Define success", "Graph and documentary Evidence"),
        (490, "Build the evaluation", "Qualify Cases · Freeze roster · Run baseline"),
        (979, "Change architecture", "Specify and implement one intervention"),
        (1468, "Compare with control", "Evaluation and Monitoring · Quality, cost, latency"),
    )
    for x, title, detail in blocks:
        emphasis = x == 1468
        fill = "workspace_action" if emphasis else "workspace_band" if x == 979 else "workspace_paper"
        figure.rect(x, 1, 425 if not emphasis else 431, 34, fill=fill,
                    border="workspace_action" if emphasis else "rule")
        figure.text(x + 11, 15, title, size=17, weight=600, tone="paper" if emphasis else "forest")
        figure.text(x + 11, 29, detail, size=14.5, tone="paper" if emphasis else "isolation")
    element(figure.root, "rect", x=642, y=46, width=805, height=37, rx=5, fill="none",
            stroke=figure.colors["workspace_action"], stroke_width=1.35, stroke_dasharray="2 4")
    figure.text(630, 69, "Adversarial testing", size=16, weight=600, tone="workspace_action", anchor="end")
    figure.rect(650, 53, 336, 23)
    figure.text(818, 69, "Targeted tests for later versions", size=16, anchor="middle")
    figure.rect(1048, 53, 389, 23, fill="qualification_fill", border="workspace_action")
    figure.text(1061, 69, "Reflection", size=17, weight=600, tone="forest")
    figure.text(1424, 69, "Form adversarial hypotheses", size=15.5, tone="isolation", anchor="end")
    for d in ("M1684 35 V64 H1437", "M1048 64 H986", "M818 53 V35", "M1260 53 V35"):
        figure.route(d, tone="workspace_action", arrow=True)
    return figure


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "editorial")
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    colors, fonts = palette(), embedded_fonts()
    reference = json.loads((HERE / "reference.json").read_text(encoding="utf-8"))
    figures = {
        "multi-source-proof": proof_figure(reference, colors, fonts),
        "multi-agent-case-generation": case_figure(colors, fonts),
        "multi-agent-case-generation-key": case_key(colors, fonts),
        "benchmark-population": population_figure(reference, colors, fonts),
        "methodology-loop": method_figure(colors, fonts),
    }
    for name, figure in figures.items():
        ET.indent(figure.root)
        ET.ElementTree(figure.root).write(output / f"{name}.svg", encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    main()

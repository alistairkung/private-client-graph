"""Draw the Section III figures using the shared Editorial lanes primitives."""

from argparse import ArgumentParser
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from draw_editorial import Figure, embedded_fonts, palette
from draw_methodology import SVG, element

HERE = Path(__file__).resolve().parent
DEFAULT_DATA = HERE.parents[1] / "sections/automate/outcomes.json"


def label(figure, x, y, text, *, size=22, weight=600, tone="forest"):
    figure.text(x, y, text, size=size, weight=weight, tone=tone, anchor="middle")


def boundary(figure, x, y, width, height, *, fill="paper", tone="isolation", dash="5 4"):
    element(figure.root, "rect", x=x, y=y, width=width, height=height, rx=6, fill=figure.colors[fill],
            stroke=figure.colors[tone], stroke_width=1.4, stroke_dasharray=dash)


def mandate(figure, width, items):
    figure.rect(1, 1, width - 2, 28, fill="workspace_band", border="workspace_band", radius=5)
    for center, text in items:
        label(figure, center, 21, text, size=20)
    for center, _ in items[1:]:
        offset = width / (2 * len(items))
        figure.route(f"M{center - offset} 7 V23", tone="rule", width=1.2)


def authoring(colors, fonts, *, model_labels=False):
    fig = Figure(1000, 135, "Autonomous Benchmark Authoring",
                 "The human owner sets the goal and limits. The Coordinator commissions Cases according to "
                 "objective and portfolio gaps. Independent reviewers evaluate frozen Sources and trusted "
                 "admission checks determine which Cases advance. Outcomes and gaps inform the next decision.",
                 colors, fonts)
    mandate(fig, 1000, [(500, "Owner mandate · Goal Setting · Resources · Guardrails")])
    fig.route("M149 29 V38", tone="isolation", arrow=True)
    boundary(fig, 15, 39, 280, 61, fill="control_fill", tone="control")
    label(fig, 155, 62, "Authoring Coordinator", size=22, tone="control")
    if model_labels:
        label(fig, 155, 87, "GPT-5.5 · Monitoring & Planning", size=16.5, tone="isolation", weight=400)
    else:
        label(fig, 155, 87, "Goal Monitoring · Planning", size=20, tone="control", weight=400)

    fig.rect(333, 38, 368, 63, fill="paper", border="rule")
    label(fig, 517, 54 if model_labels else 61, "Multi-agent Case generation", size=20 if model_labels else 22)
    if model_labels:
        label(fig, 517, 68, "DeepSeek V4 Flash · admitted Cases", size=15, tone="isolation", weight=400)
    top = 72 if model_labels else 70
    fig.rect(334, top, 366, 100 - top, fill="qualification_fill", border="qualification_fill", radius=3)
    label(fig, 517, 92, "Independent qualification", size=20, tone="qualification")
    fig.rect(740, 39, 259, 61, fill="qualification", border="qualification")
    label(fig, 869, 64, "Qualified Cases", tone="paper")
    label(fig, 869, 88, "Benchmark portfolio", size=20, tone="paper", weight=400)
    for route in ("M296 69 H329", "M702 69 H736"):
        fig.route(route, tone="workspace_action", arrow=True, width=2.4)
    fig.route("M870 102 V122 H4 V85 H15", tone="workspace_action", arrow=True, width=2)
    fig.route("M517 102 V122", tone="workspace_action", width=2)
    fig.rect(258, 110, 518, 24, fill="workspace_band", border="workspace_band", radius=3)
    label(fig, 517, 129, "Evaluation and Monitoring · Coverage gaps", size=20, tone="workspace_action")
    return fig


def research_harness(colors, fonts):
    fig = Figure(1000, 135, "Autonomous Research Harness",
                 "An owner mandate governs the Research Coordinator, multi-agent Case Generation, "
                 "Independent Qualification and Paired Evaluation. Reflection informs the next decision.",
                 colors, fonts)
    mandate(fig, 1000, [(500, "Owner mandate · Goal Setting · Resources · Guardrails")])
    fig.route("M155 29 V38", tone="isolation", arrow=True)
    boundary(fig, 15, 39, 280, 61, fill="control_fill", tone="control")
    label(fig, 155, 64, "Research Coordinator", tone="control")
    label(fig, 155, 86, "GPT-5.5 · Planning", size=17, tone="isolation", weight=400)
    fig.rect(333, 39, 368, 61, fill="paper", border="rule")
    label(fig, 517, 64, "Multi-agent Case Generation", size=22)
    label(fig, 517, 86, "Independent Qualification", size=19, tone="qualification")
    fig.rect(740, 39, 259, 61, fill="qualification", border="qualification")
    label(fig, 869, 77, "Paired Evaluation", tone="paper")
    for route in ("M296 69 H329", "M702 69 H736"):
        fig.route(route, tone="workspace_action", arrow=True, width=2.4)
    fig.route("M870 102 V122 H4 V85 H15", tone="workspace_action", arrow=True, width=2)
    fig.rect(389, 110, 256, 24, fill="workspace_band", border="workspace_band", radius=3)
    label(fig, 517, 129, "Reflection", size=20, tone="workspace_action")
    return fig


def rsi(colors, fonts):
    fig = Figure(1500, 135, "Recursive Self-Improvement architecture",
                 "The owner controls the research grant, access policy and scientific objective. In the Improver "
                 "Harness, the Analyst interprets results, the Designer proposes interventions and the Coordinator "
                 "commits a round. OpenCode implements the candidate in Development Docker. Independent admission "
                 "precedes execution. The Eval Harness isolates the two runs and scores their outputs outside "
                 "Docker using the same frozen benchmark.",
                 colors, fonts)
    mandate(fig, 1500, [(250, "Research grant · Budget, time, limits"),
                        (750, "Access policy · Files, tools, isolation"),
                        (1250, "Scientific objective · Metrics, guardrails, promotion")])
    for route in ("M212 29 V39", "M1221 29 V39"):
        fig.route(route, arrow=True)
    boundary(fig, 15, 40, 575, 60, fill="control_fill", tone="control")
    label(fig, 302, 61, "Improver Harness", size=22, tone="control")
    for x, text in [(114, "Research Analyst"), (308, "Intervention Designer"), (504, "Coordinator")]:
        label(fig, x, 88, text, size=19, tone="control")
    for route in ("M195 81 H207", "M410 81 H424"):
        fig.route(route, arrow=True, width=1.45)

    boundary(fig, 625, 40, 359, 60, fill="workspace_band", tone="workspace_action")
    label(fig, 804, 61, "Development Docker", size=22)
    label(fig, 804, 87, "OpenCode → Candidate checkout", size=20)
    fig.route("M590 81 H621", tone="workspace_action", arrow=True, width=2.2)

    boundary(fig, 1020, 39, 479, 62, tone="qualification", dash="2 4")
    fig.rect(1026, 64, 96, 31, fill="paper")
    label(fig, 1074, 77, "Eval", size=17.5, tone="qualification")
    label(fig, 1074, 94, "Harness", size=17.5, tone="qualification")
    for y, name in [(44, "Incumbent Docker"), (73, "Candidate Docker")]:
        boundary(fig, 1127, y, 166, 24, fill="qualification_fill", tone="qualification")
        label(fig, 1210, y + 17, name, size=16.5, tone="qualification")
    fig.route("M984 81 H1003 V54 H1117 V85 H1126", tone="workspace_action", arrow=True, width=1.8)
    fig.route("M1294 56 H1301 V85 H1294", tone="workspace_action", width=1.55)
    fig.route("M1301 71 H1309", tone="workspace_action", arrow=True, width=1.55)
    fig.rect(1310, 43, 184, 54, fill="qualification", border="qualification")
    label(fig, 1402, 60, "Canonical Evaluation", size=16.5, tone="paper")
    label(fig, 1402, 76, "Graph + Evidence", size=16.5, tone="paper", weight=400)
    label(fig, 1402, 91, "Frozen benchmark", size=15.5, tone="paper", weight=400)

    fig.route("M1402 98 V122 H4 V76 H15", tone="workspace_action", arrow=True, width=2)
    fig.rect(120, 110, 650, 24, fill="paper", border="paper", radius=3)
    label(fig, 445, 129, "Progress-aware execution · Bounded recovery · Trusted validation",
          size=18, tone="isolation", weight=400)
    fig.rect(800, 110, 465, 24, fill="workspace_band", border="workspace_band", radius=3)
    label(fig, 1032, 129, "Experimental feedback · Reflection", size=20, tone="workspace_action")
    return fig


def future_route(figure, d, *, stroke_tone, arrow=False):
    attrs = {"marker_end": "url(#on-forest-arrow)"} if arrow else {}
    element(figure.root, "path", d=d, fill="none", stroke=figure.colors[stroke_tone],
            stroke_width=1.55, stroke_linejoin="round", **attrs)


def future(colors, fonts, *, light_background=False, authoring_title="Autonomous Benchmark Authoring",
           show_loop_subtitles=True):
    fig = Figure(1440, 83, "Proposed shared evaluation infrastructure",
                 "In the proposed integrated future state, the human mandate governs both autonomous systems. "
                 "Qualified Cases extend the portfolio between rounds. RSI submits candidate architectures. "
                 "Protected Evaluation on frozen snapshots returns coverage gaps and experimental feedback. "
                 "Architectural improvements require independent human approval.",
                 colors, fonts)
    route_tone = "workspace_action" if light_background else "workspace_band"
    label_tone = "forest" if light_background else "paper"
    card_fill = "paper" if light_background else "workspace_band"
    card_border = "rule" if light_background else "workspace_band"
    evaluator_fill = "qualification" if light_background else "qualification_fill"
    evaluator_text = "paper" if light_background else "qualification"
    marker = element(fig.root.find(f"{{{SVG}}}defs"), "marker", id="on-forest-arrow",
                     viewBox="0 0 10 10", refX=9, refY=5, orient="auto", markerWidth=4.5, markerHeight=4.5)
    element(marker, "path", d="M0 0 L10 5 L0 10 Z", fill=colors[route_tone])
    label(fig, 720, 15, "Human-defined Goal Setting · Resource constraints · Guardrails",
          size=15.5, tone=label_tone)
    for route in ("M440 9 H175 V20", "M1000 9 H1265 V20"):
        element(fig.root, "path", d=route, stroke=colors[route_tone], fill="none",
                stroke_width=1.3, stroke_dasharray="3 3")
    for x, center, title in [(1, 175, authoring_title),
                             (1090, 1265, "Recursive Self-Improvement")]:
        fig.rect(x, 20, 349, 37, fill=card_fill, border=card_border, radius=4)
        label(fig, center, 36 if show_loop_subtitles else 44, title, size=18)
        if show_loop_subtitles:
            label(fig, center, 51, "Monitoring · Planning", size=14.5, weight=400)
    fig.rect(516, 20, 408, 37, fill=evaluator_fill, border=evaluator_fill, radius=4)
    label(fig, 720, 36, "Protected Canonical Evaluation", size=19, tone=evaluator_text)
    label(fig, 720, 51, "Quality · Cost · Latency · Frozen snapshots", size=14.5, tone=evaluator_text, weight=400)
    for route in ("M350 44 H516", "M1090 44 H924"):
        future_route(fig, route, stroke_tone=route_tone, arrow=True)
    label(fig, 433, 37, "Qualified Cases", size=14.5, tone=label_tone)
    label(fig, 1007, 37, "Candidate architectures", size=13.5, tone=label_tone)
    for route in ("M533 57 V80 H175 V57", "M907 57 V80 H1265 V57"):
        future_route(fig, route, stroke_tone=route_tone, arrow=True)
    label(fig, 354, 74, "Coverage gaps", size=15, tone=label_tone)
    label(fig, 1086, 74, "Experimental feedback", size=15, tone=label_tone)
    future_route(fig, "M720 57 V63", stroke_tone=route_tone, arrow=True)
    fig.rect(512, 64, 416, 18, fill=card_fill, border=card_border, radius=3)
    label(fig, 720, 78, "PCG improvements with independent human approval", size=15, tone="qualification")
    return fig


def authoring_funnel(data, colors, fonts):
    milestones = data["milestones"]
    descriptions = ("Commissioned", "Sources frozen", "Reached review", "Admitted")
    fig = Figure(1000, 61, "Case qualification funnel",
                 "; ".join(f"{name}: {value}" for name, value in zip(descriptions, milestones, strict=True)),
                 colors, fonts)
    for index, (count, title) in enumerate(zip(milestones, descriptions, strict=True)):
        x = 250 * index + 1
        tone = "qualification" if index == 3 else "workspace_action"
        label(fig, x + 116, 36, count, size=34, tone=tone)
        label(fig, x + 116, 51, title, size=20, tone="ink", weight=400)
        fig.rect(x, 57, 232, 3, fill="workspace_band", border="workspace_band", radius=1.5)
        fig.rect(x, 57, 232 * count / milestones[0], 3, fill=tone, border=tone, radius=1.5)
    return fig


def rsi_results(data, colors, fonts):
    fig = Figure(1500, 72, "Fixed-roster RSI intervention outcomes",
                 "R1 source pooling and R3 mandatory multiple quotes were blocked without paired scores. "
                 "R2 was initially blocked and its recovery run refuted the bundled hypothesis. "
                 "R4 was timed out before its authorized retry, whose mixed delivery left the hypothesis inconclusive. "
                 "Both evaluated candidates failed promotion guardrails. The Hackathon Baseline remained incumbent.",
                 colors, fonts)
    for x, value in [(1, "Intervention"), (780, "Δ Evidence-Adjusted F1"), (1197, "Scientific outcome")]:
        fig.text(x, 17, value, size=17.5, weight=600, tone="isolation")
    for row, (intervention, score, verdict) in enumerate([
        ("R1 · Source pooling / R3 · Mandatory multi-quote", "—", "Blocked · Untested"),
        ("R2 · Emit all support + resolve local trust references", delta(data["r2"]), "Disconfirmed"),
        ("R4 · Valid empty-result fallback", delta(data["r4"]), "Inconclusive · Mixed delivery"),
    ]):
        top = 22 + row * 16
        fig.route(f"M1 {top} H1499", tone="rule", width=1.1)
        for x, value, tone in [(1, intervention, "ink"), (780, score, "forest"),
                               (1197, verdict, "qualification" if row else "isolation")]:
            fig.text(x, top + 14, value, size=18.5, weight=600 if x else 400, tone=tone)
    return fig


def delta(round_data):
    bounds = round_data["evidence_adjusted_f1_bounds"]
    lower, upper = (f"{bounds[key] * 100:+.2f}".replace("-", "−") for key in ("lower", "upper"))
    return f"{lower} pp" if lower == upper else f"{lower} to {upper} pp"


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, default=HERE / "editorial-automation")
    args = parser.parse_args()
    data = json.loads(args.data.read_text(encoding="utf-8"))
    colors, fonts = palette(), embedded_fonts()
    figures = {
        "autonomous-benchmark-authoring.svg": authoring(colors, fonts),
        "recursive-self-improvement.svg": rsi(colors, fonts),
        "integrated-future-state.svg": future(colors, fonts),
        "qualification-funnel.svg": authoring_funnel(data["authoring"], colors, fonts),
        "rsi-trajectory.svg": rsi_results(data["rsi"], colors, fonts),
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, figure in figures.items():
        output = args.output / name
        output.write_text(serialize(figure), encoding="utf-8")


def serialize(figure):
    ET.indent(figure.root)
    return ET.tostring(figure.root, encoding="unicode") + "\n"


if __name__ == "__main__":
    main()

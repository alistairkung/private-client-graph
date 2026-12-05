"""Build the two standalone proofs for the Section II and III allocation study."""

import json
from pathlib import Path
from string import Template

from draw_automation import boundary, embedded_fonts, label, palette, serialize
from draw_editorial import Figure

HERE = Path(__file__).resolve().parent


def research_architecture():
    figure = Figure(1800, 102, "Recursive Self-Improvement architecture",
                    "An owner-configured mandate binds the Improver Harness and protected Evaluation. "
                    "The Analyst, Designer and Coordinator commit an intervention. OpenCode prepares the candidate "
                    "in Development Docker. Incumbent and Candidate Docker produce outputs for the same protected "
                    "Canonical Evaluation, whose experimental feedback returns to the Analyst.",
                    palette(), embedded_fonts())
    figure.rect(1, 1, 1798, 28, fill="workspace_band", border="workspace_band", radius=5)
    for x, name in [
        (225, "Owner-configured mandate"),
        (675, "Research grant · Budget, time, limits"),
        (1125, "Access policy · Files, tools, isolation"),
        (1575, "Scientific objective · Metrics, guardrails, promotion"),
    ]:
        label(figure, x, 21, name, size=16.5)
    for x in (450, 900, 1350):
        figure.route(f"M{x} 7 V23", tone="rule", width=1.2)
    for route in ("M282 29 V34", "M1449 29 V34"):
        figure.route(route, arrow=True, width=1.45)
    _improver(figure)
    _development(figure)
    _evaluation(figure)

    figure.route("M565 73 H590 V56 H616", tone="workspace_action", arrow=True, width=2.2)
    figure.route("M1044 68 H1076 V49 H1622 V53", tone="workspace_action", arrow=True, width=1.65)
    figure.route("M1450 89 V94 H5 V52 H20", tone="workspace_action", arrow=True, width=1.9)
    figure.rect(789, 88, 529, 13, fill="paper", border="paper", radius=2)
    label(figure, 1054, 99, "Experimental feedback · Reflection", size=15.5, tone="workspace_action")
    figure.rect(40, 88, 603, 13, fill="paper", border="paper", radius=2)
    label(figure, 341, 99, "Progress-aware execution · Bounded recovery · Trusted validation",
          size=13, tone="isolation", weight=400)
    return figure


def _improver(figure):
    boundary(figure, 20, 34, 545, 50, fill="control_fill", tone="control")
    figure.text(33, 47, "Improver Harness · Trusted research team", size=13.5, weight=600, tone="control")
    for x, title, detail in [
        (122, "Research Analyst", "Interpret results"),
        (294, "Intervention Designer", "Propose experiments"),
        (472, "Coordinator", "Select and commit"),
    ]:
        label(figure, x, 63, title, size=14.5, tone="control")
        label(figure, x, 77, detail, size=12, tone="control", weight=400)
    for route in ("M181 66 H216", "M372 66 H403"):
        figure.route(route, arrow=True, width=1.5)


def _development(figure):
    boundary(figure, 620, 34, 424, 50, fill="workspace_band", tone="workspace_action")
    figure.text(635, 47, "Development Docker", size=13.5, weight=600, tone="workspace_action")
    label(figure, 715, 63, "OpenCode agent", size=14.5)
    label(figure, 715, 77, "Implement change", size=12, weight=400)
    label(figure, 925, 63, "Candidate checkout", size=14.5)
    label(figure, 925, 77, "Editable candidate code", size=12, weight=400)
    figure.route("M777 67 H845", tone="workspace_action", arrow=True, width=1.55)


def _evaluation(figure):
    boundary(figure, 1114, 34, 685, 55, tone="qualification", dash="2 4")
    figure.text(1129, 46, "Evaluation Harness · Protected execution", size=13.5,
                weight=600, tone="qualification")
    for x, name in [(1130, "Incumbent Docker"), (1463, "Candidate Docker")]:
        boundary(figure, x, 54, 318, 14, fill="qualification_fill", tone="qualification")
        label(figure, x + 159, 64.5, name, size=12.5, tone="qualification")
    figure.route("M1289 68 V70 H1622 V68", tone="workspace_action", width=1.35)
    figure.route("M1450 70 V73", tone="workspace_action", arrow=True, width=1.35)
    figure.rect(1130, 73.5, 651, 14, fill="qualification", border="qualification", radius=2)
    label(figure, 1455, 84.5, "Canonical Evaluation · Graph + Evidence · Same frozen benchmark",
          size=12.5, tone="paper")


def generate_proofs():
    outcomes = json.loads((HERE.parent / "automate/outcomes.json").read_text(encoding="utf-8"))
    rsi = outcomes["rsi"]
    values = {
        "cohorts": outcomes["authoring"]["cohorts"],
        "proof_counts": " and ".join(str(count) for count in outcomes["authoring"]["admitted_formal_targets"]),
        "conditions": rsi["conditions"],
        "baseline": f'{rsi["incumbent_evidence_adjusted_f1"]:.1%}',
        "promotions": rsi["promotions"],
    }
    for trial in ("r2", "r4"):
        for key, metric in (("graph", "graph_f1"), ("evidence", "evidence_adjusted_f1")):
            change = rsi[trial]["deltas"][metric]
            values[f"{trial}_{key}"] = f"{change * 100:+.2f}".replace("-", "−")
    (HERE / "rsi-three-regions.svg").write_text(serialize(research_architecture()), encoding="utf-8")
    for name in ("section-ii-c", "section-iii"):
        template = Template((HERE / f"{name}.template.html").read_text(encoding="utf-8"))
        (HERE / f"{name}.html").write_text(template.substitute(values), encoding="utf-8")


if __name__ == "__main__":
    generate_proofs()

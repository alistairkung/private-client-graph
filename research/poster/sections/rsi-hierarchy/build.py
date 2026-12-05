"""Render the restored RSI architecture and populate its editorial results from verified data."""

from html import escape
import json
from pathlib import Path
from string import Template

from draw_automation import boundary, delta, label, serialize
from draw_editorial import Figure, embedded_fonts, palette
from draw_methodology import element

HERE = Path(__file__).resolve().parent


def architecture(*, compact=False, model_labels=False):
    fig = Figure(
        1300, 242 if compact else 258, "Recursive Self-Improvement architecture",
        "An owner-configured mandate governs the trusted research team, isolated development and protected "
        "evaluation. The Analyst interprets results, the Designer proposes an intervention and the Coordinator "
        "commits the experiment. OpenCode changes the candidate checkout. Incumbent and Candidate Docker "
        "produce outputs for the same Canonical Evaluation, outside their containers. Experimental feedback "
        "returns to the Research Analyst.",
        palette(), embedded_fonts(),
    )
    _mandate(fig, compact=compact)
    architecture_start = len(fig.root)
    _improver(fig, model_labels=model_labels)
    _development(fig, model_labels=model_labels)
    _evaluation(fig, model_labels=model_labels)
    fig.route("M400 186 H437 V123 H462", tone="workspace_action", arrow=True, width=2.35)
    fig.route("M753 178 H790 V104 H1171 V112", tone="workspace_action", arrow=True, width=2.35)
    fig.route("M1056 204 V229 H4 V113 H32", tone="workspace_action", arrow=True, width=2.6)
    fig.rect(431, 217, 449, 24, fill="workspace_band", border="workspace_band", radius=4)
    label(fig, 655, 235, "Experimental feedback · Reflection", size=18.5, tone="workspace_action")
    fig.text(22, 255, "Goal Setting and Monitoring · Planning", size=15.5, weight=600, tone="workspace_action")
    fig.text(1278, 255, "Progress-aware execution · Bounded recovery · Trusted validation",
             size=15.5, tone="isolation", anchor="end")
    if compact:
        routes_and_regions = list(fig.root)[architecture_start:]
        region_group = element(fig.root, "g", transform="translate(0 -16)")
        for item in routes_and_regions:
            fig.root.remove(item)
            region_group.append(item)
    return fig


def _mandate(fig, *, compact):
    fig.rect(1, 1, 1298, 44 if compact else 52, fill="workspace_band", border="workspace_band", radius=5)
    for x, title, detail in (
        (149, "Owner-configured mandate", "Trusted enforcement"),
        (456, "Research grant", "Budget · Time · Experiment limits"),
        (771, "Access policy", "Files · Tools · Information isolation"),
        (1111, "Scientific objective", "Metrics · Guardrails · Promotion criteria"),
    ):
        label(fig, x, 19 if compact else 23, title, size=18.5)
        label(fig, x, 36 if compact else 43, detail, size=16, tone="isolation", weight=400)
    for x in (297, 615, 929):
        fig.route(f"M{x} {8 if compact else 10} V{37 if compact else 44}", tone="rule", width=1.2)
    for x in (216, 1056):
        fig.route(f"M{x} {45 if compact else 54} V{50 if compact else 66}", arrow=True, width=1.65)


def _improver(fig, *, model_labels):
    boundary(fig, 17, 67, 400, 140, fill="control_fill", tone="control", dash="2 4")
    label(fig, 217, 90, "Improver Harness · Research team", size=20, tone="control")
    for y, title, detail in (
        (101, "Research Analyst", "Interpret results"),
        (137, "Intervention Designer", "Propose experiments"),
        (173, "Coordinator", "Select and commit"),
    ):
        fig.rect(33, y, 367, 25, fill="paper", border="rule", radius=4)
        fig.text(44, y + 17, title, size=16.5, weight=600, tone="control")
        if model_labels:
            fig.text(390, y + 17, "DeepSeek V4 Pro", size=15.5, tone="isolation", anchor="end")
        else:
            fig.text(390, y + 17, detail, size=15.5, tone="control", anchor="end")
    for y in (126, 162):
        fig.route(f"M216 {y} V{y + 10}", arrow=True, width=1.4)


def _development(fig, *, model_labels):
    boundary(fig, 462, 67, 304, 140, fill="workspace_band", tone="workspace_action")
    label(fig, 614, 90, "Development Docker", size=20)
    coding_detail = "DeepSeek V4 Pro" if model_labels else "Implement change"
    for y, title, detail in ((103, "OpenCode agent", coding_detail),
                             (158, "Candidate checkout", "Editable candidate code")):
        fig.rect(475, y, 278, 39, fill="paper", border="rule", radius=5)
        label(fig, 614, y + 17, title, size=18.5)
        label(fig, 614, y + 33, detail, size=15.5, tone="isolation", weight=400)
    fig.route("M614 142 V157", arrow=True, width=1.55)


def _evaluation(fig, *, model_labels):
    boundary(fig, 809, 67, 490, 140, fill="paper", tone="qualification", dash="2 4")
    label(fig, 1054, 90, "Protected Evaluation Harness", size=20, tone="qualification")
    for x, name in ((827, "Incumbent Docker"), (1062, "Candidate Docker")):
        boundary(fig, x, 113, 217, 29, fill="qualification_fill", tone="qualification")
        label(fig, x + 108.5, 128 if model_labels else 132, name,
              size=16.5 if model_labels else 17, tone="qualification")
        if model_labels:
            label(fig, x + 108.5, 139, "deepseek-flash", size=12.5, tone="isolation", weight=400)
    fig.route("M936 142 V153 H1171 V142", tone="workspace_action", width=1.65)
    fig.route("M1056 153 V165", tone="workspace_action", arrow=True, width=1.65)
    fig.rect(827, 166, 452, 37, fill="qualification", border="qualification", radius=5)
    label(fig, 1053, 183, "Canonical Evaluation", size=19, tone="paper")
    detail = "Frozen roster · Evidence judge: DeepSeek V4 Pro" if model_labels else (
        "Graph and Evidence · Same frozen roster"
    )
    label(fig, 1053, 198, detail, size=15.5, tone="workspace_band" if model_labels else "paper", weight=400)


def build():
    verified = json.loads((HERE.parent / "automate/outcomes.json").read_text(encoding="utf-8"))["rsi"]
    verdicts = {"refuted": "Disconfirmed", "inconclusive": "Inconclusive"}
    trials = {round_number: verified[f"r{round_number}"] for round_number in (2, 4)}
    if not trials[4]["failed_guardrails"]:
        raise ValueError("Refresh the Round 4 guardrail finding before rendering.")
    fields = {"trials": len(trials), "promotions": verified["promotions"], "conditions": verified["conditions"]}
    for round_number, trial in trials.items():
        fields[f"r{round_number}_delta"] = escape(delta(trial))
        fields[f"r{round_number}_verdict"] = verdicts[trial["hypothesis_disposition"]]
    template = Template((HERE / "section.template.html").read_text(encoding="utf-8"))
    (HERE / "section.html").write_text(template.substitute(fields), encoding="utf-8")
    (HERE / "rsi-architecture.svg").write_text(serialize(architecture()), encoding="utf-8")


if __name__ == "__main__":
    build()

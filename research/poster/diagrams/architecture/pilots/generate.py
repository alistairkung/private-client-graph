"""Render two editable architecture pilots from the approved PCG wireframe topology."""

import argparse
from base64 import b64encode
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
POSTER = HERE.parents[2]
REPOSITORY = POSTER.parents[1]
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)

NODES = {
    "document-sources": ("source", ("Document", "Sources")),
    "single-pass": ("control", ("Single-pass extraction",)),
    "relationship-collection": ("agent", ("Relationship", "collection agent")),
    "evidence-collection": ("agent", ("Evidence", "collection agent")),
    "dense-retrieval": ("retrieval", ("Dense retrieval", "Knowledge Retrieval")),
    "reconciliation": ("agent", ("Hybrid reconciliation", "agent")),
    "validated-graph": ("output", ("Validated", "client graph")),
    "practitioner-review": ("human", ("Practitioner", "review")),
}

MODEL_NODES = {
    "single-pass": ("Single-pass extraction", "deepseek-flash"),
    "relationship-collection": ("Relationship collection", "deepseek-flash"),
    "evidence-collection": ("Evidence collection", "deepseek-flash"),
    "dense-retrieval": ("Dense retrieval", "BAAI/bge-small-en-v1.5"),
    "reconciliation": ("Hybrid reconciliation", "deepseek-flash"),
}

# A consistent 24-unit outline scale, matching the Section I workflow glyphs.
ROLE_GLYPHS = {
    "source": "M5 3h10l4 4v14H5z M15 3v4h4 M8 11h8 M8 15h8",
    "control": "M4 6h16 M4 12h12 M4 18h8",
    "agent": "M6 6h12v12H6z M9 3v3 M15 3v3 M9 18v3 M15 18v3 M3 9h3 M3 15h3 M18 9h3 M18 15h3 M10 12h4",
    "retrieval": "M15 10a5 5 0 1 1-10 0 5 5 0 0 1 10 0z M13.5 13.5 20 20",
    "output": "M12 3v6 M5 15v-4h14v4 M9 3h6 M3 15h4v5H3z M17 15h4v5h-4z",
    "human": "M12 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M3 20v-2a5 5 0 0 1 5-5h3 M14 16l2.5 2.5L22 13",
}

EDGES = {
    "documents-to-single-pass": ("document-sources", "single-pass"),
    "single-pass-to-graph": ("single-pass", "validated-graph"),
    "documents-to-dense-retrieval": ("document-sources", "dense-retrieval"),
    "documents-to-relationship-agent": ("document-sources", "relationship-collection"),
    "documents-to-evidence-agent": ("document-sources", "evidence-collection"),
    "relationship-agent-to-merge": ("relationship-collection", "collection-merge"),
    "evidence-agent-to-merge": ("evidence-collection", "collection-merge"),
    "collection-to-reconciliation": ("collection-merge", "reconciliation"),
    "collection-to-dense-retrieval": ("collection-merge", "dense-retrieval"),
    "dense-context-to-reconciliation": ("dense-retrieval", "reconciliation"),
    "reconciliation-to-graph": ("reconciliation", "validated-graph"),
    "graph-to-review": ("validated-graph", "practitioner-review"),
}
MERGING = {"relationship-agent-to-merge", "evidence-agent-to-merge"}


def element(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{SVG}}}{tag}", {
        key.replace("_", "-"): str(value) for key, value in attrs.items()
    })


def load_tokens():
    data = json.loads((POSTER / "diagrams/diagram-tokens.json").read_text(encoding="utf-8"))
    poster_css = (POSTER / "design-exploration/tokens.css").read_text(encoding="utf-8")
    workspace_css = (REPOSITORY / "web/src/styles/workspace.css").read_text(encoding="utf-8")
    css_colors = dict(re.findall(r"--([\w-]+):\s*(#[\da-fA-F]{6});", poster_css + workspace_css))
    color_roles = data["poster_colors"] | data["workspace_colors"]
    colors = {role: css_colors[key] for role, key in color_roles.items()}
    return colors | data["accent_colors"], data["type"], data["geometry"]


def embedded_public_sans(family):
    rules = []
    fonts = REPOSITORY / "web/src/styles/fonts"
    for weight in (400, 600):
        path = fonts / f"public-sans-latin-{weight}-normal.woff2"
        encoded = b64encode(path.read_bytes()).decode("ascii")
        rules.append(f"@font-face{{font-family:'{family}';font-weight:{weight};"
                     f"src:url(data:font/woff2;base64,{encoded}) format('woff2')}}")
    return "\n".join(rules)


class Figure:
    def __init__(self, scale, height, description):
        self.scale = scale
        self.colors, self.type, self.geometry = load_tokens()
        width = round(1540 * scale)
        self.root = ET.Element(f"{{{SVG}}}svg", {
            "width": str(width), "height": str(height), "viewBox": f"0 0 {width} {height}",
            "role": "img", "aria-labelledby": "diagram-title diagram-description",
        })
        element(self.root, "title", id="diagram-title").text = "PCG architecture comparison"
        element(self.root, "desc", id="diagram-description").text = description
        defs = element(self.root, "defs")
        element(defs, "style").text = "\n" + embedded_public_sans(self.type["family"]) + "\n"
        for role in ("ink", "control", "agent", "retrieval"):
            marker = element(defs, "marker", id=f"arrow-{role}", viewBox="0 0 10 10",
                             refX=9, refY=5, orient="auto", markerWidth=self.geometry["marker"],
                             markerHeight=self.geometry["marker"])
            element(marker, "path", d="M0 0 L10 5 L0 10 Z", fill=self.colors[role])
        self.wires = element(self.root, "g", id="data-flows")
        self.components = element(self.root, "g", id="components")
        self.labels = element(self.root, "g", id="ftec-patterns")

    def x(self, value):
        return round(value * self.scale, 2)

    def text(self, parent, x, y, value, *, tone="ink", type_role="body", weight="emphasis", anchor="start"):
        element(parent, "text", x=self.x(x), y=y, fill=self.colors[tone], text_anchor=anchor,
                font_family=f'{self.type["family"]}, Arial, sans-serif', font_size=self.type[type_role],
                font_weight=self.type[weight]).text = value

    def path(self, parent, points, **attrs):
        d = "M" + " L".join(f"{self.x(x)} {y}" for x, y in points)
        return element(parent, "path", d=d, **attrs)

    def edge(self, name, tone, *points):
        upstream, downstream = EDGES[name]
        arrow = {} if name in MERGING else {"marker-end": f"url(#arrow-{tone})"}
        self.path(self.wires, points, id=name, fill="none", stroke=self.colors[tone],
                  stroke_width=self.geometry["flow"], stroke_linecap="round", stroke_linejoin="round",
                  data_from=upstream, data_to=downstream, **arrow)

    def junction(self, x, y, tone):
        element(self.wires, "circle", cx=self.x(x), cy=y, r=3.7, fill=self.colors[tone])

    def node(self, name, x, y, width, height, *, lines=None):
        role, labels = NODES[name]
        lines = lines or labels
        group = element(self.components, "g", id=name, data_role=role)
        fill, border = {
            "source": ("paper_fill", "rule"),
            "control": ("control_fill", "control"),
            "agent": ("agent_fill", None),
            "retrieval": ("retrieval_fill", None),
            "output": ("forest", None),
            "human": ("paper", "forest"),
        }[role]
        stroke = {"stroke": self.colors[border], "stroke-width": self.geometry["rule"]} if border else {}
        rect_width = self.x(x + width) - self.x(x)
        if role == "source":
            self.path(group, [(x, y), (x + width - 12, y), (x + width, y + 14),
                              (x + width, y + height), (x, y + height), (x, y)],
                      fill=self.colors[fill], **stroke)
            self.path(group, [(x + width - 12, y), (x + width - 12, y + 14), (x + width, y + 14)],
                      fill="none", **stroke)
        else:
            radius = self.geometry["agent_radius" if role == "agent" else "system_radius"]
            element(group, "rect", x=self.x(x), y=y, width=rect_width, height=height,
                    rx=radius, fill=self.colors[fill], **stroke)
        if role == "retrieval":
            element(group, "rect", x=self.x(x), y=y + 2, width=4, height=height - 4,
                    fill=self.colors["retrieval"])
        if role == "human":
            self.path(group, [(x + 9, y + 13), (x + 13, y + 18), (x + 21, y + 9)],
                      fill="none", stroke=self.colors["forest"], stroke_width=2.5)

        foreground = {"output": "paper", "control": "control", "retrieval": "retrieval"}.get(role, "ink")
        start = y + height / 2 + 8 - (len(lines) - 1) * 11.5
        for i, line in enumerate(lines):
            secondary = role == "retrieval" and i == 1
            self.text(group, x + width / 2, start + i * 23, line, tone=foreground, anchor="middle",
                      type_role="annotation" if secondary else "body",
                      weight="regular" if secondary else "emphasis")

    def workspace_node(self, name, x, y, width, height, *, model_labels=False):
        role, labels = NODES[name]
        group = element(self.components, "g", id=name, data_role=role)
        fill, border, glyph = {
            "source": ("workspace_paper", "rule", "isolation"),
            "control": ("workspace_paper", "workspace_rule", "isolation"),
            "agent": ("workspace_band", "rule", "workspace_action"),
            "retrieval": ("retrieval_fill", "retrieval", "retrieval"),
            "output": ("agent_fill", "workspace_action", "workspace_action"),
            "human": ("workspace_action", "workspace_action", "paper"),
        }[role]
        element(group, "rect", x=self.x(x), y=y, width=round(self.x(x + width) - self.x(x), 2), height=height,
                rx=self.geometry["workspace_radius"], fill=self.colors[fill], stroke=self.colors[border],
                stroke_width=self.geometry["rule"])
        element(group, "path", d=ROLE_GLYPHS[role], transform=f"translate({self.x(x) + 17} {y + height / 2 - 12})",
                fill="none", stroke=self.colors[glyph], stroke_width=1.8, stroke_linecap="round",
                stroke_linejoin="round", aria_hidden="true")

        label_x = x + 53 / self.scale
        foreground = "paper" if role == "human" else "workspace_ink"
        if model_labels and name in MODEL_NODES:
            title, model = MODEL_NODES[name]
            center_y = y + height / 2
            self.text(group, label_x, center_y - 3, title, tone=foreground)
            self.text(group, label_x, center_y + 17, model, tone="isolation",
                      type_role="annotation", weight="regular")
            return

        start = y + height / 2 + 8 - (len(labels) - 1) * 11.5
        for i, label in enumerate(labels):
            secondary = role == "retrieval" and i == 1
            self.text(group, label_x, start + i * 23, label, tone=glyph if secondary else foreground,
                      type_role="annotation" if secondary else "body",
                      weight="regular" if secondary else "emphasis")

    def annotation(self, x, y, value, tone="isolation", *, anchor="start"):
        self.text(self.labels, x, y, value, tone=tone, type_role="annotation", anchor=anchor, weight="regular")

    def route_name(self, x, y, value, tone):
        self.text(self.labels, x, y, value, tone=tone, type_role="route_name")

    def svg(self):
        included = {node.get("id") for node in self.wires if node.tag == f"{{{SVG}}}path"}
        if included != EDGES.keys():
            raise ValueError("The pilot routes differ from the architecture topology.")
        ET.indent(self.root)
        return ET.tostring(self.root, encoding="utf-8", xml_declaration=True)


def lanes(*, model_labels=False):
    f = Figure(1.57, 322, "Horizontal baseline and Dense RAG pilot routes share Document Sources, "
               "graph validation and practitioner review. A solid outline highlights the Dense RAG pilot, "
               "which adds parallel collection and retrieved context.")
    emphasis = ET.Element(f"{{{SVG}}}g", {"id": "dense-pilot-emphasis", "aria-hidden": "true"})
    f.root.insert(list(f.root).index(f.wires), emphasis)
    element(emphasis, "rect", x=f.x(210), y=87, width=f.x(910), height=228, rx=f.geometry["workspace_radius"],
            fill="none", stroke=f.colors["workspace_action"], stroke_opacity=0.48, stroke_width=f.geometry["rule"])
    f.edge("documents-to-single-pass", "control", (87, 142), (87, 55), (235, 55))
    f.edge("single-pass-to-graph", "control", (485, 55), (1225, 55), (1225, 140))
    f.edge("documents-to-relationship-agent", "agent", (193, 182), (222, 182), (222, 149), (249, 149))
    f.edge("documents-to-evidence-agent", "agent", (222, 182), (222, 226), (249, 226))
    f.edge("documents-to-dense-retrieval", "retrieval", (87, 222), (87, 303), (701, 303), (701, 284))
    f.edge("relationship-agent-to-merge", "agent", (489, 149), (517, 149), (517, 182))
    f.edge("evidence-agent-to-merge", "agent", (489, 226), (517, 226), (517, 182))
    f.edge("collection-to-reconciliation", "agent", (517, 182), (867, 182))
    f.edge("collection-to-dense-retrieval", "retrieval", (638, 182), (638, 224))
    f.edge("dense-context-to-reconciliation", "retrieval", (811, 254), (930, 254), (930, 221))
    f.edge("reconciliation-to-graph", "agent", (1099, 182), (1137, 182))
    f.edge("graph-to-review", "ink", (1313, 182), (1352, 182))
    for x, y, tone in ((222, 182, "agent"), (517, 182, "agent"), (638, 182, "retrieval")):
        f.junction(x, y, tone)
    for name, bounds in {
        "document-sources": (13, 142, 180, 80),
        "single-pass": (235, 31, 250, 48),
        "relationship-collection": (249, 120, 240, 58),
        "evidence-collection": (249, 197, 240, 58),
        "dense-retrieval": (591, 224, 220, 60),
        "reconciliation": (867, 143, 232, 78),
        "validated-graph": (1137, 140, 176, 84),
        "practitioner-review": (1352, 140, 175, 84),
    }.items():
        f.workspace_node(name, *bounds, model_labels=model_labels)
    f.route_name(235, 21, "Hackathon Baseline", "control")
    f.route_name(249, 108, "Dense RAG pilot", "agent")
    f.annotation(249, 274, "Parallelization · Multi-Agent Collaboration", "agent")
    f.annotation(442, 296, "Source texts", "retrieval", anchor="middle")
    f.annotation(647, 209, "Queries", "retrieval")
    f.annotation(820, 244, "Adds context", "retrieval")
    if model_labels:
        f.annotation(821, 278, "Knowledge Retrieval", "retrieval")
    f.annotation(999, 244, "Reasoning", "agent")
    f.annotation(1225, 246, "Guardrails", "forest", anchor="middle")
    f.annotation(1439, 246, "Human in the Loop", "forest", anchor="middle")
    return f.svg()


def comparison():
    f = Figure(1.67, 344, "Document Sources enter from above, with a single-pass baseline at left "
               "and the Dense RAG pilot at right. Both paths end in shared validation and practitioner review.")
    f.edge("documents-to-single-pass", "ink", (773, 61), (773, 82), (190, 82), (190, 123))
    f.edge("documents-to-relationship-agent", "ink", (602, 82), (602, 123))
    f.edge("documents-to-evidence-agent", "ink", (773, 82), (859, 82), (859, 123))
    f.edge("documents-to-dense-retrieval", "ink", (859, 82), (1233, 82), (1233, 123))
    f.edge("relationship-agent-to-merge", "agent", (602, 182), (602, 209), (741, 209))
    f.edge("evidence-agent-to-merge", "agent", (859, 182), (859, 209), (741, 209))
    f.edge("collection-to-reconciliation", "agent", (741, 209), (741, 235))
    f.edge("collection-to-dense-retrieval", "retrieval", (741, 209), (741, 222), (1188, 222), (1188, 189))
    f.edge("dense-context-to-reconciliation", "retrieval", (1278, 189), (1278, 261), (899, 261))
    f.edge("single-pass-to-graph", "control", (190, 182), (190, 306), (1024, 306))
    f.edge("reconciliation-to-graph", "agent", (899, 280), (993, 280), (993, 290), (1024, 290))
    f.edge("graph-to-review", "ink", (1239, 298), (1301, 298))
    for x, y, tone in ((602, 82, "ink"), (773, 82, "ink"), (859, 82, "ink"), (741, 209, "agent")):
        f.junction(x, y, tone)
    for name, bounds in {
        "document-sources": (648, 4, 250, 57),
        "single-pass": (23, 123, 334, 59),
        "relationship-collection": (492, 123, 220, 59),
        "evidence-collection": (749, 123, 220, 59),
        "dense-retrieval": (1119, 123, 228, 66),
        "reconciliation": (636, 235, 263, 56),
        "validated-graph": (1024, 276, 215, 45),
        "practitioner-review": (1301, 276, 226, 45),
    }.items():
        if name in ("validated-graph", "practitioner-review", "document-sources"):
            f.node(name, *bounds, lines=(" ".join(NODES[name][1]),))
        else:
            f.node(name, *bounds)
    f.route_name(23, 110, "Hackathon Baseline", "control")
    f.route_name(458, 110, "Dense RAG pilot", "agent")
    f.annotation(730, 200, "Parallelization · Multi-Agent Collaboration", "agent", anchor="middle")
    f.annotation(975, 214, "Queries", "retrieval")
    f.annotation(1010, 253, "Adds context", "retrieval")
    f.annotation(768, 301, "Reasoning", "agent", anchor="middle")
    f.annotation(1132, 336, "Guardrails", "forest", anchor="middle")
    f.annotation(1414, 336, "Human in the Loop", "forest", anchor="middle")
    return f.svg()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, renderer in (("editorial-lanes", lanes), ("parallel-comparison", comparison)):
        (args.output / f"{name}.svg").write_bytes(renderer() + b"\n")


if __name__ == "__main__":
    main()

"""Generate the poster's editable PCG architecture SVG.

Run `python3 draw_architecture.py` for the SVG or add `--png` for a 2×
preview (requires CairoSVG 2.8.2 and its system Cairo library).

Source checkpoints: the original Case 01 application at 27405f9a
(application/case_analysis.py, extract.py and graph.py) and the Dense pilot
at a1f93c76 (application/dense_intake.py and application/dense_analysis.py),
all under private_client_graph/.
"""

from argparse import ArgumentParser
from pathlib import Path
from xml.etree import ElementTree as ET


WIDTH, HEIGHT = 1498, 420
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)

NAVY = "#182b39"
PALETTES = {
    "shared": ("#f1f4f6", "#526674"),
    "baseline": ("#eaf2fb", "#355b82"),
    "agentic": ("#eaf5ee", "#2e644c"),
    "dense": ("#f3ecfa", "#6c458d"),
    "output": (NAVY, NAVY),
}


def element(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{SVG}}}{tag}", {
        key.replace("_", "-"): str(value) for key, value in attrs.items()
    })


def label(parent, x, y, value, *, color=NAVY, anchor="start", size=23, weight=700):
    element(parent, "text", x=x, y=y, fill=color, text_anchor=anchor, font_size=size,
            font_family="Arial, Liberation Sans, sans-serif", font_weight=weight).text = value


def box(parent, name, palette, x, y, width, height, *lines):
    fill, ink = PALETTES[palette]
    group = element(parent, "g", id=name)
    element(group, "rect", x=x, y=y, width=width, height=height, rx=8,
            fill=fill, stroke=ink, stroke_width=1.5)
    first_line = y + height / 2 + 8 - 13 * (len(lines) - 1)
    color = "#ffffff" if palette == "output" else NAVY
    for index, line in enumerate(lines):
        label(group, x + width / 2, first_line + index * 26, line, color=color, anchor="middle")


def flow(parent, name, palette, path, *, arrow=True):
    _, ink = PALETTES[palette]
    marker = {"marker_end": f"url(#arrow-{palette})"} if arrow else {}
    element(parent, "path", id=name, d=path, fill="none", stroke=ink,
            stroke_width=2.5, stroke_linecap="round", stroke_linejoin="round", **marker)


def draw_flows(root):
    edges = element(root, "g", id="data-flows")
    flow(edges, "documents-to-single-pass", "baseline", "M78 185 V100 H260")
    flow(edges, "single-pass-to-graph", "baseline", "M480 100 H1001 V204 H1035")
    flow(edges, "documents-to-dense-retrieval", "dense", "M155 185 V151 H664 V211")
    flow(edges, "documents-to-relationship-agent", "agentic", "M196 224 H224 V259 H260")
    flow(edges, "documents-to-evidence-agent", "agentic", "M224 259 V350 H260")
    flow(edges, "relationship-agent-to-merge", "agentic", "M480 259 H512 V304", arrow=False)
    flow(edges, "evidence-agent-to-merge", "agentic", "M480 350 H512 V304", arrow=False)
    flow(edges, "collection-to-reconciliation", "agentic", "M512 304 H774")
    flow(edges, "collection-to-dense-retrieval", "dense", "M544 304 V240 H568")
    flow(edges, "dense-context-to-reconciliation", "dense", "M760 240 H870 V257")
    flow(edges, "reconciliation-to-graph", "agentic", "M966 304 H1001 V244 H1035")
    flow(edges, "graph-to-review", "shared", "M1235 224 H1280")
    for x, y, palette in [(224, 259, "agentic"), (512, 304, "agentic"), (544, 304, "dense")]:
        element(edges, "circle", cx=x, cy=y, r=3.4, fill=PALETTES[palette][1])


def draw_components(root):
    nodes = element(root, "g", id="components")
    box(nodes, "document-sources", "shared", 32, 185, 164, 78, "Document", "sources")
    box(nodes, "single-pass", "baseline", 260, 65, 220, 70, "Single-pass", "extraction")
    box(nodes, "relationship-collection", "agentic", 260, 223, 220, 72, "Relationship", "collection agent")
    box(nodes, "evidence-collection", "agentic", 260, 314, 220, 72, "Evidence", "collection agent")
    box(nodes, "dense-retrieval", "dense", 568, 211, 192, 58, "Dense retrieval")
    box(nodes, "reconciliation", "agentic", 774, 257, 192, 94, "Hybrid", "reconciliation", "agent")
    box(nodes, "validated-graph", "output", 1035, 185, 200, 78, "Validated", "client graph")
    box(nodes, "practitioner-review", "shared", 1280, 185, 186, 78, "Practitioner", "review")

    label(nodes, 260, 46, "Hackathon baseline", color=PALETTES["baseline"][1], size=25)
    label(nodes, 260, 186, "Dense RAG architecture", color=PALETTES["agentic"][1], size=25)
    label(nodes, 260, 211, "Parallel Discovery", color=PALETTES["agentic"][1], size=17)
    label(nodes, 557, 288, "Queries", color=PALETTES["dense"][1], size=17)
    label(nodes, 815, 228, "Adds context", color=PALETTES["dense"][1], anchor="middle", size=17)


def draw_patterns(root):
    patterns = element(root, "g", id="ftec-patterns")
    annotations = (
        (370, 407, "Parallelization · Multi-Agent Collaboration", "agentic"),
        (664, 262, "Knowledge Retrieval", "dense"),
        (870, 373, "Reasoning", "agentic"),
        (1135, 286, "Guardrails", "shared"),
        (1373, 286, "Human in the Loop", "shared"),
    )
    for x, y, name, palette in annotations:
        label(patterns, x, y, name, color=PALETTES[palette][1], anchor="middle", size=15, weight=400)


def draw():
    root = ET.Element(f"{{{SVG}}}svg", width=str(WIDTH), height=str(HEIGHT), viewBox=f"0 0 {WIDTH} {HEIGHT}",
                      role="img", attrib={"aria-labelledby": "diagram-title diagram-description"})
    element(root, "title", id="diagram-title").text = "Private Client Graph architecture"
    element(root, "desc", id="diagram-description").text = (
        "The Hackathon baseline extracted relationships from a document in one pass. In the Dense RAG "
        "architecture, parallel collection agents feed Hybrid reconciliation directly and supply retrieval queries. "
        "Dense retrieval draws on the documents and adds context to Hybrid reconciliation. Both paths produce a validated "
        "private client graph for practitioner review. Human in the Loop refers to confirming or discarding "
        "a proposal in the current workflow. The Hackathon showcase offered read-only review."
    )
    defs = element(root, "defs")
    for palette in ("shared", "baseline", "agentic", "dense"):
        marker = element(defs, "marker", id=f"arrow-{palette}", viewBox="0 0 11 11",
                         markerWidth=11, markerHeight=11, markerUnits="userSpaceOnUse",
                         refX=11, refY=5.5, orient="auto")
        element(marker, "path", d="M0 0 L11 5.5 L0 11 Z", fill=PALETTES[palette][1])

    element(root, "rect", id="background", width=WIDTH, height=HEIGHT, fill="#ffffff")
    draw_flows(root)
    draw_components(root)
    draw_patterns(root)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def main():
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--png", action="store_true", help="Also render a 2× PNG using CairoSVG")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent,
                        help="Write the SVG and any preview to this directory")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    output = args.output / "pcg-architecture.svg"
    svg = draw()
    output.write_bytes(svg)
    if args.png:
        from cairosvg import svg2png

        svg2png(bytestring=svg, write_to=str(output.with_suffix(".png")), scale=2)


if __name__ == "__main__":
    main()

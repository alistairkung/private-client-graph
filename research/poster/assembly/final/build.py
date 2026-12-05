"""Produce the compact A0 module variants while preserving their standalone sources."""

from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from draw_automation import future, serialize
from draw_editorial import case_key, embedded_fonts, method_figure, palette, population_figure
from draw_methodology import SVG

HERE = Path(__file__).resolve().parent
POSTER = HERE.parents[1]
SECTIONS = POSTER / "sections"


def load_builder(name, directory):
    spec = spec_from_file_location(name, directory / "build.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_variant(name, source, base, styles):
    relative_base = f"../../sections/{base}/"
    head = f'<base href="{relative_base}">'
    structure = source.replace("<head>", f"<head>\n{head}", 1)
    (HERE / f"{name}.html").write_text(structure.replace("</head>", f"<style>{styles}</style>\n</head>"),
                                       encoding="utf-8")


def build_product():
    directory = SECTIONS / "build"
    data = json.loads((directory / "content.json").read_text(encoding="utf-8"))
    data["page_mm"][1] = 269
    for region, size in (("graph", (3948, 2436)), ("evidence", (3090, 498))):
        path = HERE / "captures" / f"evergreen-{region}.png"
        if not path.is_file():
            raise FileNotFoundError(path)
        data["screenshot"][region].update(path=f"../../assembly/final/captures/{path.name}", source_px=size,
                                           box_px=(0, 0, *size))
    data["context"] = [
        {
            "heading": "The challenge of client continuity",
            "text": "Private-client lawyers covering colleagues’ meetings must reconstruct unfamiliar family and "
                    "trust relationships from extensive records. Missing context can undermine client confidence.",
        },
        {
            "heading": "From documents to verifiable understanding",
            "text": "PCG uses agentic AI to turn Matter files into an interactive relationship graph. Lawyers can "
                    "inspect the exact supporting passages and retain professional judgement over the result.",
        },
    ]
    data["practitioner_insight"]["text"] = "Clients expect continuity when another lawyer steps in."
    data["architecture"]["caption"] = (
        "Evaluation models · DeepSeek Flash for generative stages · BGE-small-en-v1.5 for Dense Retrieval. "
        "Standard intake is single-pass. Dense RAG was an opt-in pilot."
    )
    builder = load_builder("product_section", directory)
    source = builder.build(data)
    insight = re.search(r'<aside class="practitioner-insight".*?</aside>', source, re.DOTALL).group()
    source = source.replace(f"    {insight}\n", "").replace("</section></div>", f"</section>{insight}</div>", 1)
    write_variant("build", source, "build", """
.sheet { grid-template-rows: 23mm 103mm 16mm 121mm; gap: 2mm; }
.screenshot { grid-template-columns: 150mm minmax(0, 1fr); }
.capture-detail { padding-block-start: 3mm; }
.evidence-pair { margin-block-start: 8mm; }
.architecture figure { margin-block-start: .2mm; }
.architecture figcaption { margin-block-start: .2mm; }
""")


def build_methodology():
    directory = SECTIONS / "evaluate-methodology"
    data = json.loads((directory / "content.json").read_text(encoding="utf-8"))
    data["page_mm"][1] = 217
    data["subtitle"] = "Adversarial testing-led, evaluation-driven development"
    data["method"]["caption"] = ("Targeted Cases expand later benchmark versions. Comparisons freeze inputs, including reused "
                                   "upstream outputs. Failure-led Case design risks benchmark overfitting.")
    data["method"]["alt"] = ("Reflection and failure-mode analysis guide the next intervention and targeted adversarial "
                               "Cases, covering alias ambiguity, distracting relationships, superseded roles, joint "
                               "documentary proof and large Source collections. Comparisons use frozen inputs.")
    loop = method_figure(palette(), embedded_fonts(), adversarial=True)
    (HERE / "adversarial-methodology.svg").write_text(serialize(loop), encoding="utf-8")
    reference = json.loads((POSTER / "diagrams/methodology/reference.json").read_text(encoding="utf-8"))
    population = population_figure(reference, palette(), embedded_fonts(), benchmark_runs=True)
    (HERE / "benchmark-population.svg").write_text(serialize(population), encoding="utf-8")
    data["population"]["alt"] = data["population"]["alt"].replace(
        "Matched arms A and B reuse the same frozen roster.", "Both benchmark runs use the same frozen population."
    )
    data["qualification"]["text"] = ("V4 used two blind readings and documentary reconciliation. Both retained v5 "
                                      "admissions used the five-seat profile shown here.")
    data["qualification"]["caption"] = ("Benchmark v5 · Parallelization and Multi-Agent Collaboration · "
                                           "Deterministic admission follows adjudication")
    data["qualification"]["key_alt"] = (
        "Benchmark v5 qualification profile. DeepSeek V4 Flash for Matter design and Source authoring. "
        "The five blind seats use two DeepSeek V4 Flash, two GPT-5 mini and one Claude Haiku 4.5. "
        "Gemini 3.8 Flash adjudicates Evidence."
    )
    key = case_key(palette(), embedded_fonts(), model_labels=True)
    (HERE / "qualification-key.svg").write_text(serialize(key), encoding="utf-8")
    data["proof"]["text"] = "Graph F1 credits a correct edge regardless of its documentary Evidence."
    data["proof"]["caption"] = ("Benchmark v4 · Condition B1. α is the proportion of expected relationship instances "
                                 "with formal proof targets.")
    art = POSTER / "diagrams/methodology/editorial/multi-agent-case-generation.svg"
    diagram = ET.parse(art)
    root = diagram.getroot()
    duplicate_roles = {"Matter Designer", "Source Authors", "Blind reviewers", "Evidence Adjudicator"}
    for item in root.findall(f"{{{SVG}}}text"):
        if item.text in duplicate_roles:
            root.remove(item)
    diagram.write(HERE / "qualification.svg", encoding="utf-8", xml_declaration=True)
    builder = load_builder("methodology_section", directory)
    source = builder.build(data).replace('src="../../diagrams/methodology/editorial/multi-agent-case-generation.svg"',
                                         'src="../../assembly/final/qualification.svg"')
    source = source.replace('src="../../diagrams/methodology/editorial/multi-agent-case-generation-key.svg"',
                            'src="../../assembly/final/qualification-key.svg"')
    source = source.replace('src="../../diagrams/methodology/editorial/methodology-loop.svg"',
                            'src="../../assembly/final/adversarial-methodology.svg"')
    source = source.replace('src="../../diagrams/methodology/editorial/benchmark-population.svg"',
                            'src="../../assembly/final/benchmark-population.svg"')
    write_variant("methodology", source, "evaluate-methodology", """
.sheet { grid-template-rows: 23mm 41mm 115mm 29mm; gap: 3mm; }
.features { margin-block-start: 0; }
.features .intro { min-height: 23mm; }
.method { position: relative; }
.method figcaption { position: absolute; inset: .7mm 0 auto auto; max-width: 554mm; }
.proof .intro { display: flex; align-items: baseline; gap: 5mm; min-height: 12mm; }
.proof .intro h2 { white-space: nowrap; margin-block-end: 0; }
.qualification figcaption { margin-block-start: .5mm; }
""")


def build_results():
    source = (SECTIONS / "evaluate-results/section.html").read_text(encoding="utf-8")
    before, section, _ = source.partition('  <section class="benchmark"')
    if not section:
        raise ValueError("Expected the canonical Benchmark v4 documentary gains strip.")
    builder = load_builder("results_section", SECTIONS / "evaluate-results")
    data = builder.load_data()
    gains = builder.benchmark_strip(builder.design_rows(data), data, print_headline=True)
    masthead_strip = before.partition('<main class="sheet">')[0] + f'<main class="sheet">\n{gains}\n</main>\n</body>\n</html>'
    write_variant("documentary-gains", masthead_strip, "evaluate-results", """
@page { size: 793mm 44mm; margin: 0; }
:root { --sheet-height: 43.7mm; }
body { position: relative; width: 793mm; height: 43.7mm; }
.sheet { width: 100%; height: auto; display: block; }
.benchmark { position: absolute; inset: 0; padding-block: 1.5mm 1mm; }
.benchmark header { margin-block-end: .65mm; }
.benchmark-measures strong { font-size: 46pt; }
.benchmark-detail { margin-block-start: .6mm; }
.benchmark-note { margin-block-start: .8mm; }
""")

    charts = before + "</main>\n</body>\n</html>\n"
    charts = charts.replace(
        "Benchmark v4 · More stages did not reliably improve documentary reasoning",
        "Benchmark v4 · Provider aliases: deepseek-flash (generation), deepseek-v4-pro (semantic Evidence) · "
        "Dense encoder: BGE-small-en-v1.5",
    )
    start = charts.index('      <div class="coverage">')
    end = charts.index("      </div>", start) + len("      </div>")
    charts = charts[:start] + """      <div class="coverage">
        <p>Average across both runs. Quality covers 34 qualified Conditions per run. Reference-rate cost and reconstructed runtime cover all 35 Conditions per run, including U8.</p>
        <p>Cost caps mark bounds. Arrows start at known subtotals. Vertical caps show unresolved Evidence credit. Runtime is unavailable for 08–11. ID 10 has exact-only Evidence. Graph counts pool both benchmark runs.</p>
      </div>""" + charts[end:]
    charts = charts.replace("reference provider cost per arm", "reference-rate provider cost per benchmark run")
    charts = charts.replace("reconstructed operational latency per arm", "reconstructed runtime per benchmark run")
    for basis in ("cost", "latency"):
        file = f"evidence-f1-vs-{basis}.svg"
        charts = charts.replace(f'src="figures/{file}"', f'src="../../assembly/final/scatter/{file}"')
    write_variant("results", charts, "evaluate-results", """
@page { size: 793mm 216mm; margin: 0; }
:root { --sheet-height: 215.7mm; }
.sheet { grid-template-rows: 23mm minmax(0, 1fr); }
.tradeoffs figure + figure { margin-block-start: 2mm; }
.coverage { margin-block-start: 1.4mm; }
""")


def build_authoring():
    source = (SECTIONS / "automation-allocation/section-ii-c.html").read_text(encoding="utf-8")
    prior = ("Expanding benchmark coverage motivated a goal-driven authoring loop. Live development cohorts exercised "
             "Case generation and independent qualification.")
    updated = ("In Coordinator studies, GPT-5.5 commissioned targeted adversarial Cases for evaluation gaps. "
               "Independent qualification controlled admission.")
    if prior not in source:
        raise ValueError("Expected the retained Benchmark v5 authoring introduction.")
    write_variant("section-ii-c", source.replace(prior, updated), "automation-allocation", "")


def build_rsi():
    directory = SECTIONS / "rsi-hierarchy"
    builder = load_builder("rsi_section", directory)
    (HERE / "rsi-architecture.svg").write_text(
        serialize(builder.architecture(compact=True, model_labels=True)), encoding="utf-8"
    )
    proposed_integration = future(palette(), embedded_fonts(), light_background=True)
    (HERE / "proposed-integration.svg").write_text(serialize(proposed_integration), encoding="utf-8")
    source = (directory / "section.html").read_text(encoding="utf-8")
    source = source.replace('src="rsi-architecture.svg"', 'src="../../assembly/final/rsi-architecture.svg"')
    source = source.replace('src="../../diagrams/methodology/editorial-automation/integrated-future-state.svg"',
                            'src="../../assembly/final/proposed-integration.svg"')
    source = source.replace("Completed paired trials", "Completed live paired trials")
    source = source.replace("Fixed 34-Condition development roster",
                            "Exploratory · 34 fixed development Conditions · Provider-free replay verified")
    source = source.replace("      <p>Qualified Cases expand the portfolio between rounds.</p>\n", "")
    write_variant("rsi", source, "rsi-hierarchy", """
@page { size: 793mm 182mm; margin: 0; }
body { height: 181.7mm; }
.sheet { grid-template-rows: 23mm 99mm minmax(0, 1fr); gap: 2mm; }
.future { padding-block-start: 2mm; background: var(--frame); color: var(--ink); }
.future h2 { color: var(--forest); }
.future .proposal { color: var(--action); }
.future img { inset-inline: 30mm; width: calc(100% - 60mm); bottom: 1.5mm; }
""")


if __name__ == "__main__":
    build_product()
    build_methodology()
    build_results()
    build_authoring()
    build_rsi()

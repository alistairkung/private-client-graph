"""Produce the compact A0 module variants while preserving their standalone sources."""

from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
from string import Template

from draw_automation import future, research_harness, serialize
from draw_editorial import embedded_fonts, labelled_case_figure, method_figure, palette, population_figure

HERE = Path(__file__).resolve().parent
POSTER = HERE.parents[1]
SECTIONS = POSTER / "sections"


def load_builder(name, directory, filename="build.py"):
    spec = spec_from_file_location(name, directory / filename)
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
    architecture = load_builder("architecture_diagram", POSTER / "diagrams/architecture/pilots", "generate.py")
    (HERE / "build-architecture.svg").write_bytes(architecture.lanes(model_labels=True))
    data["architecture"]["path"] = "../../assembly/final/build-architecture.svg"
    data["architecture"]["alt"] += (
        " Benchmark v4 generation uses the historical deepseek-flash alias. "
        "The Dense RAG encoder is BAAI/bge-small-en-v1.5."
    )
    data["workflow"]["steps"][1]["detail"] += " · deepseek-flash"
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
    data["method"]["caption"] = ("Matched comparisons use frozen inputs and reuse upstream outputs where required. "
                                   "Failure-led Case design risks benchmark overfitting.")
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
    data["qualification"]["heading"] = "Benchmark v5 qualification"
    data["qualification"]["text"] = ("Benchmark v4 used two blind readings and documentary reconciliation. "
                                      "Both preliminary v5 admissions used this five-seat profile.")
    data["qualification"]["caption"] = ("Parallelization and Multi-Agent Collaboration · "
                                           "Deterministic admission follows adjudication")
    data["qualification"]["alt"] = (
        "Benchmark v5 qualification profile. DeepSeek V4 Flash for Matter design and Source authoring. "
        "The five blind seats use two DeepSeek V4 Flash, two GPT-5 Mini and one Claude Haiku 4.5, "
        "with a majority threshold of at least three votes. Gemini 3.8 Flash adjudicates Evidence. "
        "Deterministic checks gate admission."
    )
    qualification = labelled_case_figure(palette(), embedded_fonts())
    (HERE / "qualification.svg").write_text(serialize(qualification), encoding="utf-8")
    data["proof"]["heading"] = "Benchmark v4 proof example"
    data["proof"]["text"] = "Graph F1 credits a correct edge regardless of its documentary Evidence."
    data["proof"]["caption"] = ("Condition B1. α is the proportion of expected relationship instances "
                                 "with formal proof targets.")
    builder = load_builder("methodology_section", directory)
    source = builder.build(data, qualification_artwork="../../assembly/final/qualification.svg")
    source = source.replace('src="../../diagrams/methodology/editorial/methodology-loop.svg"',
                            'src="../../assembly/final/adversarial-methodology.svg"')
    source = source.replace('src="../../diagrams/methodology/editorial/benchmark-population.svg"',
                            'src="../../assembly/final/benchmark-population.svg"')
    source = source.replace(
        '</h2>\n    <figure>',
        '</h2>\n'
        '    <p class="test-dimensions">Adversarial test dimensions · Aliases and identity ambiguity · '
        'Distracting relationships · Superseded roles · Multi-Source proof · Large Source collections</p>\n'
        '    <figure>',
        1,
    )
    write_variant("methodology", source, "evaluate-methodology", """
.sheet { grid-template-rows: 23mm 46mm 113mm 29mm; gap: 2mm; }
.features { margin-block-start: 0; }
.features .intro { min-height: 23mm; }
.method { position: relative; }
.test-dimensions { position: absolute; inset: .7mm 0 auto auto; color: var(--muted); font-size: 16pt; }
.proof .intro { display: flex; align-items: baseline; gap: 5mm; min-height: 12mm; }
.proof .intro h2 { white-space: nowrap; margin-block-end: 0; }
.qualification .intro h2 { margin-block-end: .3mm; }
.qualification figcaption { margin-block-start: .5mm; }
""")


def build_results():
    directory = SECTIONS / "evaluate-results"
    builder = load_builder("results_section", directory)
    data = builder.load_data()
    content = json.loads((directory / "content.json").read_text(encoding="utf-8"))
    content["subtitle"] = "Reconciliation improved documentary proof in the original matched comparison."
    content.pop("live_note", None)
    content["tradeoff_notes"] = ("Two matched runs. Quality covers 34 qualified Conditions each. "
                                 "Reference-rate cost and runtime cover 35, including U8.")
    content["findings"] = [
        ("Parallelization and Multi-Agent Collaboration", "Parallel Discovery lost graph quality. "
         "Hybrid Reconciliation recovered most of it."),
        content["findings"][1],
        ("Knowledge Retrieval and Resource Aware Optimization", "In the original matched retrieval study, Dense RAG "
         "lowered provider cost versus full-context Hybrid and ran longer. Dense remains the leading deployment "
         "candidate. All retrieval variants failed the original Q8 criteria."),
    ]
    source = builder.build(content, data)
    before, section, _ = source.partition('  <section class="benchmark"')
    if not section:
        raise ValueError("Expected the canonical Benchmark v4 documentary gains strip.")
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
    charts = charts.replace('  </header>',
                            '    <p class="comparison-scope">Benchmark v4 · One selected observation per design</p>\n'
                            '  </header>', 1)
    for basis in ("cost", "latency"):
        file = f"evidence-f1-vs-{basis}.svg"
        charts = charts.replace(f'src="figures/{file}"', f'src="../../assembly/final/scatter/{file}"')
    write_variant("results", charts, "evaluate-results", """
@page { size: 793mm 216mm; margin: 0; }
:root { --sheet-height: 215.7mm; }
.sheet { grid-template-rows: 23mm minmax(0, 1fr); }
.heading .comparison-scope { margin-inline-start: auto; font-size: 19pt; color: var(--forest); }
.tradeoffs figure + figure { margin-block-start: 2mm; }
.coverage { margin-block-start: 1.4mm; }
.coverage p { text-wrap: pretty; }
.findings { margin-block-start: 1.8mm; gap: 1mm; }
.live-note { margin-block-start: 2mm; padding-block-start: 1mm; }
""")


def build_arh():
    study = json.loads((HERE / "arh-study.json").read_text(encoding="utf-8"))
    if study["architecture_verdict"] != study["mechanism_verdict"]:
        raise ValueError("The ARH result strip needs separate verdict labels.")
    diagram = research_harness(palette(), embedded_fonts())
    (HERE / "authoring.svg").write_text(serialize(diagram), encoding="utf-8")
    template = Template((HERE / "arh.template.html").read_text(encoding="utf-8"))
    parent_f1 = study["parent_graph_f1"]
    reflector_f1 = study["reflector_graph_f1"]
    source = template.substitute(
        study,
        parent_f1=f"{parent_f1:.2%}",
        reflector_f1=f"{reflector_f1:.2%}",
        gain=f"{100 * (reflector_f1 - parent_f1):+.2f}",
        verdict=study["architecture_verdict"],
    )
    write_variant("arh", source, "automation-allocation", "")


def build_rsi():
    directory = SECTIONS / "rsi-hierarchy"
    builder = load_builder("rsi_section", directory)
    (HERE / "rsi-architecture.svg").write_text(
        serialize(builder.architecture(compact=True)), encoding="utf-8"
    )
    proposed_integration = future(palette(), embedded_fonts(), light_background=True,
                                  authoring_title="Autonomous Research Harness", show_loop_subtitles=False)
    (HERE / "proposed-integration.svg").write_text(serialize(proposed_integration), encoding="utf-8")
    builder.build()
    source = (directory / "section.html").read_text(encoding="utf-8")
    source = source.replace('src="rsi-architecture.svg"', 'src="../../assembly/final/rsi-architecture.svg"')
    rsi, future_start, _ = source.partition('  <section class="future"')
    if not future_start:
        raise ValueError("Expected a proposed integration section in the standalone RSI module.")
    write_variant("rsi", rsi + "</main>\n</body>\n</html>\n", "rsi-hierarchy", """
@page { size: 793mm 131mm; margin: 0; }
body { height: 130.7mm; }
.sheet { grid-template-rows: 23mm 106mm; gap: 2mm; }
""")
    integration = (HERE / "integration.template.html").read_text(encoding="utf-8")
    write_variant("integration", integration, "rsi-hierarchy", "")


if __name__ == "__main__":
    build_product()
    build_methodology()
    build_results()
    build_arh()
    build_rsi()

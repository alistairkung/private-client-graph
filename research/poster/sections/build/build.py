"""Generate the editable Section I HTML from its copy and registered crop geometry."""

from argparse import ArgumentParser
from html import escape
import json
from os.path import relpath
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICONS = {
    "sources": '<path d="M3 5h6l2 2h10v3m-10 8H3V5"/><circle cx="16" cy="15" r="4"/><path d="m19 18 3 3"/>',
    "graph": '<circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="18" r="2.5"/>'
             '<circle cx="19" cy="18" r="2.5"/><path d="m10.8 7.2-4.6 8.6m7-8.6 4.6 8.6M7.5 18h9"/>',
    "evidence": '<path d="M5 12V3h10l4 4v6m-4-10v4h4m-11 3h7m-5 3h2"/>'
                '<circle cx="13" cy="17" r="3.5"/><path d="m15.5 19.5 3 3"/>',
    "review": '<circle cx="9" cy="6" r="3"/><path d="M3 20v-2a5 5 0 0 1 5-5h3m3 3 2.5 2.5L22 13"/>',
}


def crop_markup(capture, region):
    crop = capture[region]
    width, height = crop.get("source_px", capture["source_px"])
    x1, y1, x2, y2 = crop["box_px"]
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        raise ValueError(f"Crop outside the source capture: {crop['box_px']}")
    crop_w, crop_h = x2 - x1, y2 - y1
    style = (
        f"--crop-ratio: {crop_w} / {crop_h}; --crop-scale: {100 * width / crop_w:.6f}%; "
        f"--crop-left: {-100 * x1 / crop_w:.6f}%; --crop-top: {-100 * y1 / crop_h:.6f}%"
    )
    return (f'<div class="capture-pane capture-{region}" style="{style}">'
            f'<img src="{escape(crop.get("path", capture["path"]))}" alt="{escape(crop["alt"])}"></div>')


def showcase_markup(data, insight):
    return f"""<figure class="screenshot" aria-labelledby="capture-title">
  {crop_markup(data, "graph")}
  <div class="capture-detail">
    <div class="capture-title"><h2 id="capture-title">{escape(data["title"])}</h2><p>{escape(data["scope"])}</p></div>
    <figure class="evidence-pair" aria-labelledby="selected-relationship">
      <h3 id="selected-relationship">{escape(data["relationship"])}</h3>
      {crop_markup(data, "evidence")}
      <figcaption>{escape(data["caption"])}</figcaption>
    </figure>
    <aside class="practitioner-insight" aria-labelledby="insight-label">
      <p><strong id="insight-label">{escape(insight["label"])}</strong> {escape(insight["text"])}</p>
      <p class="insight-attribution">{escape(insight["attribution"])}</p>
    </aside>
  </div>
</figure>"""


def workflow_markup(data):
    items = []
    for step in data["steps"]:
        icon = f'<svg viewBox="0 0 24 24" aria-hidden="true">{ICONS[step["icon"]]}</svg>'
        items.append(f'<li>{icon}<div><strong>{escape(step["label"])}</strong>'
                     f'<p>{escape(step["detail"])}</p></div></li>')
    return f'<h2>{escape(data["heading"])}</h2><ol>{"".join(items)}</ol>'


def build(data):
    width, height = data["page_mm"]
    copy = "".join(f'<section><h2>{escape(item["heading"])}</h2><p>{escape(item["text"])}</p></section>'
                   for item in data["context"])
    diagram = data["architecture"]
    for source in (diagram["path"], data["screenshot"]["path"]):
        if not (HERE / source).is_file():
            raise FileNotFoundError(source)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>I — Build | Private Client Graph research poster</title>
<link rel="stylesheet" href="../../design-exploration/tokens.css">
<link rel="stylesheet" href="layout.css">
<style>
@page {{ size: {width}mm {height}mm; margin: 0; }}
:root {{ --sheet-width: {width}mm; --sheet-height: {height}mm; }}
</style>
</head>
<body>
<main class="sheet">
  <header class="act" data-region="Act heading"><h1><span>I</span>{escape(data["title"])}</h1><p>{escape(data["subtitle"])}</p></header>
  <div class="hero" data-region="Practitioner story and screenshot">
    <div class="context">{copy}</div>
    {showcase_markup(data["screenshot"], data["practitioner_insight"])}
  </div>
  <section class="workflow" data-region="Practitioner workflow">{workflow_markup(data["workflow"])}</section>
  <section class="architecture" data-region="Architectural evolution">
    <h2>{escape(diagram["title"])}</h2>
    <figure>
      <img src="{escape(diagram["path"])}" alt="{escape(diagram["alt"])}">
      <figcaption>{escape(diagram["caption"])}</figcaption>
    </figure>
  </section>
</main>
</body>
</html>
"""


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--diagram", type=Path, help="Architecture SVG to use for a comparison proof")
    parser.add_argument("--output", default="section.html", help="HTML filename in the Section I directory")
    args = parser.parse_args()
    if Path(args.output).name != args.output or not args.output.endswith(".html"):
        parser.error("--output must be an HTML filename in the Section I directory")
    if args.diagram and args.output == "section.html":
        parser.error("An alternate diagram requires a separate --output file")
    content = json.loads((HERE / "content.json").read_text(encoding="utf-8"))
    if args.diagram:
        content["architecture"]["path"] = relpath(args.diagram.resolve(), HERE)
    (HERE / args.output).write_text(build(content), encoding="utf-8")


if __name__ == "__main__":
    main()

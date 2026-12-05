"""Build the editable standalone Section II.A proof."""

from html import escape
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARTWORK = "../../diagrams/methodology/editorial"


def image(region, file_key="file", alt_key="alt"):
    path = f"{ARTWORK}/{region[file_key]}"
    if not (HERE / path).is_file():
        raise FileNotFoundError(path)
    return f'<img src="{escape(path)}" alt="{escape(region[alt_key])}">'


def introduction(region):
    return f'<div class="intro"><h2>{escape(region["heading"])}</h2><p>{escape(region["text"])}</p></div>'


def build(content, *, qualification_artwork=None):
    width, height = content["page_mm"]
    proof = content["proof"]
    qualification = content["qualification"]
    population = content["population"]
    method = content["method"]
    if qualification_artwork is None:
        qualification_markup = f"""<div class="agent-flow">
          {image(qualification)}
          {image(qualification, "key", "key_alt")}
        </div>"""
    else:
        qualification_markup = f'<img src="{escape(qualification_artwork)}" alt="{escape(qualification["alt"])}">'
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>II.A — Evaluation methodology | Private Client Graph</title>
<link rel="stylesheet" href="../../design-exploration/tokens.css">
<link rel="stylesheet" href="layout.css">
<style>
@page {{ size: {width}mm {height}mm; margin: 0; }}
:root {{ --sheet-width: {width}mm; --sheet-height: {height}mm; }}
</style>
</head>
<body>
<main class="sheet">
  <header class="act" data-region="Act heading">
    <h1><span>II</span>{escape(content["title"])}</h1>
    <p>{escape(content["subtitle"])}</p>
  </header>
  <section class="method" data-region="Human-led evaluation loop">
    <h2>{escape(method["heading"])}</h2>
    <figure>
      {image(method)}
      <figcaption>{escape(method["caption"])}</figcaption>
    </figure>
  </section>
  <div class="features">
    <section class="qualification" data-region="Independent qualification">
      {introduction(qualification)}
      <figure>
        {qualification_markup}
        <figcaption>{escape(qualification["caption"])}</figcaption>
      </figure>
    </section>
    <section class="proof" data-region="Documentary proof">
      {introduction(proof)}
      <figure>
        {image(proof)}
        <figcaption>{escape(proof["caption"])}</figcaption>
      </figure>
    </section>
  </div>
  <section class="population" data-region="Benchmark v4 population">
    <h2>{escape(population["heading"])}</h2>
    {image(population)}
  </section>
</main>
</body>
</html>
"""


if __name__ == "__main__":
    data = json.loads((HERE / "content.json").read_text(encoding="utf-8"))
    (HERE / "section.html").write_text(build(data), encoding="utf-8")

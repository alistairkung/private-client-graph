"""Build both editable A0 layouts from the shared poster copy and millimetre grid."""

import argparse
from html import escape
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read_json(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def region(name, bounds, content, *, tag="section"):
    variables = ("x", "y", "w", "h")
    geometry = "; ".join(f"--{variable}: {value}mm" for variable, value in zip(variables, bounds, strict=True))
    return f'<{tag} class="region {name}" data-region="{name}" style="{geometry}">\n{content}\n</{tag}>'


def masthead(content):
    return (
        '<div class="title-block">'
        f'<p class="course">{escape(content["course"])}</p>'
        f'<h1>{escape(content["title"])}</h1>'
        f'<p class="subtitle">{escape(content["subtitle"])}</p>'
        f'<p class="byline">{escape(content["byline"])}</p></div>'
        f'<p class="abstract">{escape(content["abstract"])}</p>'
    )


def findings(content):
    items = [
        '<div><dt>'
        f'<span class="value">{escape(item["value"])}</span>'
        f'<span class="finding-label">{escape(item["title"])}</span></dt>'
        f'<dd>{escape(item["context"])}</dd></div>'
        for item in content["items"]
    ]
    return f'<h2>{escape(content["title"])}</h2><dl>{"".join(items)}</dl>'


def figure(image, height):
    source = HERE / image["src"]
    if not source.is_file():
        raise FileNotFoundError(source)
    text = escape(image.get("caption", ""))
    caption = f"<figcaption>{text}</figcaption>" if text else ""
    return (
        f'<figure><img src="{escape(image["src"])}" alt="{escape(image["alt"])}" '
        f'style="--image-height: {height}mm">{caption}</figure>'
    )


def comparison_table(data):
    headers = "".join(f'<th scope="col">{escape(header)}</th>' for header in data["headers"])
    rows = []
    for label, *values in data["rows"]:
        values_html = "".join(f"<td>{escape(value)}</td>" for value in values)
        rows.append(f'<tr><th scope="row">{escape(label)}</th>{values_html}</tr>')
    return f'<table class="comparison-table"><thead><tr>{headers}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def section(data, heights, *, heading="h2"):
    parts = [f'<{heading}>{escape(data["title"])}</{heading}>']
    if "text" in data:
        parts.append(f'<p class="intro">{escape(data["text"])}</p>')
    if "items" in data:
        items = "".join(
            f'<div><dt>{escape(item["label"])}</dt><dd>{escape(item["text"])}</dd></div>'
            for item in data["items"]
        )
        parts.append(f'<dl class="observations">{items}</dl>')
    if "images" in data:
        images = "".join(figure(image, height) for image, height in zip(data["images"], heights, strict=True))
        parts.append(f'<div class="figures">{images}</div>')
    if "table" in data:
        parts.append(comparison_table(data["table"]))
    if "textAfter" in data:
        parts.append(f'<p class="closing">{escape(data["textAfter"])}</p>')
    return "\n".join(parts)


def build(name, layout, page, content):
    bounds = layout["regions"]
    parts = [region("masthead", bounds["masthead"], masthead(content), tag="header")]
    for key, placement in bounds.items():
        if key == "findings":
            parts.append(region(key, placement, findings(content[key])))
        elif key == "comparison":
            title = escape(content[key]["title"])
            context = escape(content[key]["context"])
            parts.append(region(key, placement, f"<h2>{title}</h2><p>{context}</p>"))
        elif key in content.get("acts", {}):
            act = content["acts"][key]
            heading = f'<h2><span>{escape(act["number"])}</span>{escape(act["title"])}</h2>'
            parts.append(region(f"act {key}", placement, f'{heading}<p>{escape(act["context"])}</p>', tag="header"))
        elif key in content["sections"]:
            copy = section(content["sections"][key], layout["imageHeights"].get(key, ()),
                           heading="h3" if "acts" in content else "h2")
            parts.append(region(f"story-region {key}", placement, copy))
    footer = f'<span>{escape(content["status"])}</span><span>{escape(layout["title"])} · A0 portrait</span>'
    parts.append(region("footer", bounds["footer"], footer, tag="footer"))
    width, height = page
    body = "\n".join(parts)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{escape(layout["title"])} | Private Client Graph</title>
<link rel="stylesheet" href="tokens.css">
<link rel="stylesheet" href="poster.css">
<style>
@page {{ size: {width}mm {height}mm; margin: 0; }}
:root {{ --page-width: {width}mm; --page-height: {height}mm; }}
</style>
</head>
<body>
<main class="poster {name}">
{body}
</main>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    layout = read_json("layouts.json")
    for name, composition in layout["concepts"].items():
        content = read_json(composition.get("content", "content.json"))
        path = HERE / f"{name}.html"
        path.write_text(build(name, composition, layout["page"], content), encoding="utf-8")


if __name__ == "__main__":
    main()

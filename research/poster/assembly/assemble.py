"""Place the current poster module proofs onto one A0 vector page at 100% scale."""

from argparse import ArgumentParser
import json
from pathlib import Path

from pypdf import PdfReader, PdfWriter

HERE = Path(__file__).resolve().parent
POINTS_PER_MM = 72 / 25.4


def read_module(path, width_mm, height_mm, check_text):
    reader = PdfReader(path)
    if len(reader.pages) != 1:
        raise ValueError(f"Expected a one-page proof at {path}")
    page = reader.pages[0]
    actual_width = float(page.mediabox.width) / POINTS_PER_MM
    actual_height = float(page.mediabox.height) / POINTS_PER_MM
    if abs(actual_width - width_mm) > .5 or abs(actual_height - height_mm) > .5:
        raise ValueError(f"Unexpected proof size at {path}: {actual_width:.2f} × {actual_height:.2f} mm")
    if check_text not in " ".join(page.extract_text().split()):
        raise ValueError(f"Expected current module text in {path}: {check_text}")
    return page


def assemble(layout, proof_dir, output):
    page_width, page_height = layout["page_mm"]
    width = layout["content_width_mm"]
    left = layout["left_margin_mm"]
    top = layout["first_top_mm"]
    modules = layout["modules"]
    used_height = sum(module["height_mm"] + module["gap_after_mm"] for module in modules)
    if top + used_height != layout["last_bottom_mm"]:
        raise ValueError("The assembled modules do not fit the vertical budget.")
    if 2 * left + width != page_width or top + used_height > page_height:
        raise ValueError("The assembled modules do not fit the A0 sheet.")

    writer = PdfWriter()
    poster = writer.add_blank_page(page_width * POINTS_PER_MM, page_height * POINTS_PER_MM)
    for module in modules:
        path = HERE.parent / module["asset"] if "asset" in module else proof_dir / module["proof"]
        source = read_module(path, width, module["height_mm"], module["check_text"])
        x = left * POINTS_PER_MM
        y = (page_height - top) * POINTS_PER_MM - float(source.mediabox.height)
        poster.merge_translated_page(source, x, y)
        print(f'{module["name"]:27s} y={top:4} mm  height={module["height_mm"]:3} mm')
        top += module["height_mm"] + module["gap_after_mm"]

    writer.add_metadata({"/Title": "Private Client Graph | FTEC5660 A0 assembly proof",
                         "/Author": "Alistair Chi Chuen Kung; Shun Hang Raphael Chung"})
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as stream:
        writer.write(stream)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--proofs", type=Path, required=True, help="Directory with current masthead, II.C and III PDFs.")
    parser.add_argument("--layout", type=Path, default=HERE / "layout.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.layout.read_text(encoding="utf-8"))
    assemble(config, args.proofs, args.output)

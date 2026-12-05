"""Render the poster-ready figures, editable tables and grouped contact sheet."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')

from PIL import Image, ImageDraw  # noqa: E402

from charts import save_figure  # noqa: E402
from quantitative_figures import inventory as figures  # noqa: E402
from quantitative_tables import inventory as tables, render_table, write_markdown  # noqa: E402
from quantitative_style import configure  # noqa: E402
from replication_data import load_overlay  # noqa: E402

HERE = Path(__file__).resolve().parent


def render(data, output, overlay=None):
    configure()
    by_section: dict[str, list[Path]] = {}
    table_inventory = tables(data, overlay)
    chart_inventory = figures(data, overlay)
    for name in [*chart_inventory, *table_inventory]:
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if name in table_inventory:
            table = table_inventory[name]
            figure = render_table(table)
            _validate_table_width(figure)
            write_markdown(destination.with_suffix('.md'), table)
        else:
            figure = chart_inventory[name]()
        save_figure(figure, destination)
        by_section.setdefault(destination.parent.name, []).append(destination.with_suffix('.png'))
    _contact_sheet(by_section, output / 'contact-sheet.png')


def _validate_table_width(figure):
    figure.canvas.draw()
    renderer = figure.canvas.get_renderer()
    for (row, column), cell in figure.axes[0].tables[0].get_celld().items():
        label = cell.get_text()
        if label.get_window_extent(renderer).width > cell.get_window_extent(renderer).width * .945:
            raise ValueError(f'Table column {column}, row {row} is too narrow for {label.get_text()!r}')


def _contact_sheet(sections, destination):
    width, height = 720, 460
    columns = 3
    section_height = 28
    rows = sum((len(paths) + columns - 1) // columns for paths in sections.values())
    contact = Image.new('RGB', (columns * width, rows * height + len(sections) * section_height), '#e7edf0')
    draw = ImageDraw.Draw(contact)
    offset = 0
    for section, paths in sections.items():
        draw.text((12, offset + 7), section.replace('-', ' ').upper(), fill='#182a36')
        offset += section_height
        for i, path in enumerate(paths):
            left = i % columns * width
            top = offset + i // columns * height
            draw.rectangle((left + 3, top + 2, left + width - 4, top + height - 4), fill='white')
            with Image.open(path) as image:
                image.thumbnail((width - 22, height - 29), Image.Resampling.LANCZOS)
                contact.paste(image.convert('RGB'), (left + (width - image.width) // 2,
                                                     top + (height - 22 - image.height) // 2))
            draw.text((left + 12, top + height - 18), path.stem.replace('_', ' '), fill='#182a36')
        offset += ((len(paths) + columns - 1) // columns) * height
    contact.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=HERE / 'quantitative/data/quantitative.json')
    parser.add_argument('--output', type=Path, default=HERE / 'quantitative')
    args = parser.parse_args()
    overlay = load_overlay() if args.input.resolve() == HERE / 'quantitative/data/quantitative.json' else None
    render(json.loads(args.input.read_text()), args.output, overlay)


if __name__ == '__main__':
    main()

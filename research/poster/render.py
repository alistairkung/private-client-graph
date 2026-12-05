"""Generate the functional PNG/SVG inventory and PNG contact sheets."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')

from PIL import Image, ImageDraw
from charts import inventory, save_figure
from style import configure

HERE = Path(__file__).resolve().parent


def contact_sheet(paths, destination, columns=3):
    tile_width, tile_height = 650, 445
    rows = (len(paths) + columns - 1) // columns
    sheet = Image.new('RGB', (tile_width * columns, tile_height * rows), '#e7ecee')
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(paths):
        with Image.open(path) as image:
            image.thumbnail((tile_width - 18, tile_height - 27), Image.Resampling.LANCZOS)
            x = index % columns * tile_width
            y = index // columns * tile_height
            draw.rectangle((x + 3, y + 3, x + tile_width - 4, y + tile_height - 4), fill='white')
            sheet.paste(image.convert('RGB'), (x + (tile_width - image.width) // 2, y + 8))
            draw.text((x + 12, y + tile_height - 19), path.stem.replace('_', ' '), fill='#182a36')
    sheet.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=HERE / 'data/poster.json')
    parser.add_argument('--output', type=Path, default=HERE / 'figures')
    args = parser.parse_args()
    data = json.loads(args.data.read_text())
    args.output.mkdir(parents=True, exist_ok=True)
    configure()
    paths = []
    for name, chart in inventory(data):
        path = args.output / name
        save_figure(chart(), path)
        paths.append(path.with_suffix('.png'))
    contact_sheet(paths, args.output / 'contact-sheet.png')


if __name__ == '__main__':
    main()

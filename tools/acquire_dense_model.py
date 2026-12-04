"""Acquire the pinned asset snapshot. Workbench inference itself is offline."""
import argparse
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from private_client_graph.research.dense_encoder import ASSETS, MODEL_ID, MODEL_REVISION, verify_asset


def acquire(directory: Path) -> None:
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    origin = f'https://huggingface.co/{MODEL_ID}/resolve/{MODEL_REVISION}'
    with TemporaryDirectory(dir=directory) as staging:
        for name, expected in ASSETS.items():
            destination = directory / name
            if destination.exists():
                verify_asset(destination, expected)
                continue
            asset = f'onnx/{name}' if name == 'model.onnx' else name
            temporary = Path(staging) / name
            with urlopen(f'{origin}/{asset}', timeout=120) as response, temporary.open('wb') as stream:
                shutil.copyfileobj(response, stream)
            verify_asset(temporary, expected)
            try:
                os.link(temporary, destination)
            except FileExistsError:
                verify_asset(destination, expected)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    acquire(parser.parse_args().directory.resolve())

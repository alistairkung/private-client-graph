"""Render the verified frozen U8 documents and qualify them with the app extractor."""
import argparse
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import re

from pypdf import PdfReader

from private_client_graph.application.pdf_acquisition import extract_pdf_source
from private_client_graph.application.proposal_sources import MAX_TOTAL_PDF_BYTES
from private_client_graph.models.source import Source
from private_client_graph.research.benchmark_v4 import load_workload

from .seed import require, save

CORPUS = 'benchmark-v4-u8-pdf-v1'
FOLDER_NAME = 'PCG U8 Matter — Synthetic'
COUNT = 65


@dataclass(frozen=True)
class Document:
    ordinal: int
    source_id: str
    title: str
    filename: str
    original_sha256: str
    extracted_sha256: str
    pdf_sha256: str
    pdf_bytes: int
    pages: int
    whitespace_changes: Sequence[tuple[str, int, int, int, int]]


def digest(data: bytes | str) -> str:
    return sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def _wrap_line(line: str, width: float, font: str) -> Iterator[str]:
    from reportlab.pdfbase.pdfmetrics import stringWidth  # type: ignore[import-untyped, import-not-found]

    start = end = 0
    for match in re.finditer(r'\S+\s*', line):
        if end > start and stringWidth(line[start:match.end()].rstrip(), font, 11) > width:
            yield line[start:end]
            start = match.start()
        end = match.end()
    yield line[start:]


def _paginate(text: str, width: float, font: str) -> Iterator[list[str]]:
    """Split only at original blank lines, where the app joins PDF pages."""
    lines: list[str] = []
    rows = 0
    for paragraph in text.split('\n\n'):
        paragraph_lines = paragraph.split('\n')
        occupied = sum(len(list(_wrap_line(line, width, font))) for line in paragraph_lines)
        require(occupied <= 53, 'A U8 paragraph exceeds the readable page layout')
        if lines and rows + occupied + 1 > 53:
            yield lines
            lines, rows = [], 0
        if lines:
            lines.append('')
            rows += 1
        lines.extend(paragraph_lines)
        rows += occupied
    yield lines


def _render(source: Source, font_path: Path) -> bytes:
    from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped, import-not-found]
    from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped, import-not-found]
    from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped, import-not-found]
    from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped, import-not-found]

    font = 'U8 Documentary Text'
    if font not in pdfmetrics.getRegisteredFontNames():
        embedded = TTFont(font, str(font_path), asciiReadable=False)
        # The embedded font's Unicode map retains hard line breaks as space glyphs.
        embedded.face.charToGlyph[10] = embedded.face.charToGlyph[32]
        embedded.face.charWidths[10] = embedded.face.charWidths[32]
        pdfmetrics.registerFont(embedded)
    width, height = A4
    output = BytesIO()
    pdf = Canvas(output, pagesize=A4, invariant=True, pageCompression=True)
    pdf.setTitle(source.title)
    pdf.setSubject(f'Frozen synthetic Source {source.id}')
    for lines in _paginate(source.text, width - 100, font):
        baseline = height - 55
        body = pdf.beginText(50, baseline)
        body.setFont(font, 11)
        row = 0
        for index, original in enumerate(lines):
            wraps = list(_wrap_line(original, width - 100, font))
            for offset, line in enumerate(wraps):
                # Text rise controls visual placement. Only original newlines are encoded.
                body.setTextOrigin(50, baseline)
                body.setRise(-row * 14)
                newline = offset == len(wraps) - 1 and index < len(lines) - 1
                body.textOut(line + ('\n' if newline else ''))
                row += 1
        pdf.drawText(body)
        pdf.showPage()
    pdf.save()
    return output.getvalue()


def prepare(custody: Path, output: Path, font: Path) -> dict:
    workload = load_workload(custody)
    sources = workload.consensus_state.sources
    require(len(sources) == COUNT, 'Frozen U8 Source count differs')
    require(output.is_dir() and output.stat().st_mode & 0o077 == 0, 'Use a private 0700 corpus directory')
    pdf_dir = output / 'pdf'
    pdf_dir.mkdir(mode=0o700, exist_ok=True)
    documents = []
    extracted_by_id = {}
    for ordinal, source in enumerate(sources, 1):
        pdf = _render(source, font)
        extracted = extract_pdf_source(pdf)
        require(extracted.split() == source.text.split(), 'Rendered U8 Source has a non-layout difference')
        changes = [row for row in SequenceMatcher(None, source.text, extracted, autojunk=False).get_opcodes()
                   if row[0] != 'equal']
        filename = f'{ordinal:02d}-{source.id}.pdf'
        path = pdf_dir / filename
        require(not path.exists() or path.read_bytes() == pdf, 'Existing staged PDF differs')
        path.write_bytes(pdf)
        extracted_by_id[source.id] = extracted
        documents.append(Document(
            ordinal, source.id, source.title, filename, digest(source.text), digest(extracted),
            digest(pdf), len(pdf), len(PdfReader(BytesIO(pdf)).pages), changes,
        ))

    require(sum(row.pdf_bytes for row in documents) <= MAX_TOTAL_PDF_BYTES, 'U8 exceeds the collection byte limit')
    state = workload.consensus_state
    evidence = {row.id: row for row in state.evidence}
    reference_count = present_count = 0
    for relationship in state.relationships:
        for evidence_id in relationship.evidence_ids:
            row = evidence[evidence_id]
            reference_count += 1
            present_count += row.supporting_text in extracted_by_id[row.source_id]
    manifest = {
        'corpus': CORPUS,
        'source_file_sha256': workload.roster.definition.consensus.source_file_sha256,
        'renderer': {'reportlab': version('reportlab'), 'font_sha256': digest(font.read_bytes())},
        'extractor': {'pypdf': version('pypdf')},
        'documents': [asdict(row) for row in documents],
    }
    save(output / 'corpus.json', manifest)
    # This count pertains to the reference. Keep it separate from seeding input.
    save(output / 'reference-fidelity.json', {'exact': present_count, 'total': reference_count})
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('custody', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('font', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    manifest = prepare(args.custody, args.output, args.font)
    print(f'Verified {len(manifest["documents"])} PDF Sources with the authoritative extractor.')


if __name__ == '__main__':
    main()

"""Publish the settled lexical–dense comparison without changing its Run artifacts."""
import argparse
from pathlib import Path

from private_client_graph.research.artifacts import Bundle, checksum, write_json_once
from private_client_graph.research.semantic_evidence.assessment import publish_directory
from .architecture_baseline_api import read_architecture_leaderboard
from .dense_closeout import project_retrieval_row
from .dense_experiment import ARMS
from .lexical_dense_leaderboard import (
    DENSE_PROJECTION_SHA256, LexicalDenseLeaderboardCapsule, append_lexical_dense_characterization, read_paired_report,
)


def publish_lexical_dense_closeout(baseline: Path, bm25: Path, dense: Path, report_path: Path,
                                   destination: Path, bundles: tuple[Bundle, Bundle]) -> Path:
    raw = report_path.read_bytes()
    report = read_paired_report(raw)
    if tuple(bundle.path.name for bundle in bundles) != tuple(report['run_ids']):
        raise ValueError('Lexical–dense closeout requires the original Arm A and Arm B Run directories')
    board = read_architecture_leaderboard(baseline, bm25, dense, expected_dense_projection_sha256=DENSE_PROJECTION_SHA256)
    controls = {row.run_id: row for row in board.rows}
    rows = tuple(project_retrieval_row(bundle, arm, controls[arm.hybrid],
        report['arms'][arm.name]['comparison']['cache_aware_reconciliation_usd']['lexical_dense'])
        for bundle, arm in zip(bundles, ARMS, strict=True))
    capsule = LexicalDenseLeaderboardCapsule.model_validate({
        'dense_projection_sha256': DENSE_PROJECTION_SHA256,
        'paired_report_sha256': checksum(raw), 'rows': rows,
    })
    with publish_directory(destination) as staging:
        retained = staging / 'paired-report.json'
        retained.write_bytes(raw)
        retained.chmod(0o600)
        projection = staging / 'projection.json'
        write_json_once(projection, capsule.model_dump(mode='json'))
        write_json_once(staging / 'projection-sha256.json', checksum(projection.read_bytes()))
        append_lexical_dense_characterization(board, staging, dense_projection_sha256=capsule.dense_projection_sha256)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline', 'bm25', 'dense', 'report', 'destination'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    parser.add_argument('runs', nargs=2, type=Path)
    args = parser.parse_args()
    a, b = (Bundle.open(path.resolve()) for path in args.runs)
    print(publish_lexical_dense_closeout(args.baseline.resolve(), args.bm25.resolve(), args.dense.resolve(),
        args.report.resolve(), args.destination.resolve(), (a, b)))


if __name__ == '__main__':
    main()

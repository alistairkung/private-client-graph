"""Append one sealed dense comparison to the verified architecture leaderboard."""
import json
from pathlib import Path

from pydantic import Field

from private_client_graph.research.agent_designs import (
    DENSE_HYBRID_RECONCILIATION, HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION, get_agent_design,
)
from private_client_graph.research.artifacts import checksum
from .architecture_baseline_api import (
    ArchitectureBaselineRow, ArchitectureComparison, ArchitectureLeaderboard, DenseCharacterization,
    _private_file, _require_private_directory,
)


class DenseLeaderboardCapsule(DenseCharacterization):
    bm25_projection_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    rows: tuple[ArchitectureBaselineRow, ArchitectureBaselineRow]
    comparisons: list[ArchitectureComparison]


def append_dense_characterization(leaderboard: ArchitectureLeaderboard, directory: Path, *,
                                  bm25_projection_sha256: str,
                                  expected_projection_sha256: str | None = None) -> ArchitectureLeaderboard:
    _require_private_directory(directory)
    raw = _private_file(directory, 'projection.json').read_bytes()
    digest = checksum(raw)
    if json.loads(_private_file(directory, 'projection-sha256.json').read_bytes()) != digest:
        raise ValueError('Dense characterization projection seal does not match')
    if expected_projection_sha256 is not None and digest != expected_projection_sha256:
        raise ValueError('Dense characterization does not match the pinned dense projection')
    capsule = DenseLeaderboardCapsule.model_validate_json(raw)
    if capsule.bm25_projection_sha256 != bm25_projection_sha256:
        raise ValueError('Dense characterization requires its original sealed comparators')
    report = _private_file(directory, 'paired-report.json').read_bytes()
    if checksum(report) != capsule.paired_report_sha256:
        raise ValueError('Dense paired report does not match its commitment')
    verdict = {'outcome': capsule.progression, 'failed': capsule.failed_gates, 'inconclusive': capsule.inconclusive_gates}
    paired_report = json.loads(report)
    if not isinstance(paired_report, dict) or paired_report.get('dense_q8') != verdict:
        raise ValueError('Dense characterization differs from the retained Q8 verdict')
    _verify_dense_comparison(leaderboard, capsule)
    status = DenseCharacterization.model_validate(capsule.model_dump(exclude={
        'bm25_projection_sha256', 'rows', 'comparisons',
    }))
    return ArchitectureLeaderboard.model_validate({
        **leaderboard.model_dump(), 'rows': [*leaderboard.rows, *capsule.rows],
        'comparisons': [*leaderboard.comparisons, *capsule.comparisons], 'dense_characterization': status,
    })


def _verify_dense_comparison(leaderboard: ArchitectureLeaderboard, capsule: DenseLeaderboardCapsule) -> None:
    design = get_agent_design(DENSE_HYBRID_RECONCILIATION).label
    incoming = {row.arm: row for row in capsule.rows}
    run_ids = {row.run_id for row in capsule.rows}
    if (set(incoming) != {'A', 'B'} or len(run_ids) != 2
            or run_ids & {row.run_id for row in leaderboard.rows}
            or run_ids != {inspection.run_id for inspection in capsule.runs}
            or any((row.architecture, row.version, row.label) != (design.id, design.version, design.name)
                   or row.semantic.state not in ('complete', 'complete_with_failures')
                   or row.semantic.campaign_stop is not None for row in capsule.rows)):
        raise ValueError('Dense characterization requires two distinct settled registered Runs')

    controls = (HYBRID_RECONCILIATION, RETRIEVED_HYBRID_RECONCILIATION)
    known = {(row.arm, row.architecture): row for row in leaderboard.rows}
    required = set()
    for arm, treatment in incoming.items():
        origin = treatment.operations.graph.origin_run_id
        for architecture in controls:
            control = known.get((arm, architecture))
            if (control is None or origin is None or treatment.qualified_graph.inputs != 34
                    or control.operations.graph.origin_run_id != origin or _matter_scope(treatment) != _matter_scope(control)):
                raise ValueError('Dense characterization must use each same-arm retained Discovery and Condition scope')
            required.add((arm, control.run_id, treatment.run_id))

    supplied = {(row.arm, row.left_run_id, row.right_run_id) for row in capsule.comparisons}
    if (required != supplied or len(supplied) != len(capsule.comparisons)
            or any(row.architecture != design.id or not row.shared_upstream or not row.comparable
                   or row.paired_bounds is None for row in capsule.comparisons)):
        raise ValueError('Dense characterization requires both verified comparisons per arm')


def _matter_scope(row: ArchitectureBaselineRow) -> list[tuple[str, int]]:
    return sorted((matter.matter, matter.conditions) for matter in row.matters)

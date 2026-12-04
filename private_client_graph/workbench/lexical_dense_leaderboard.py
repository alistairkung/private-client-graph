"""Project the sealed lexical–dense experiment through read-only Workbench contracts."""
from decimal import Decimal
import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from private_client_graph.research.agent_designs import (
    DENSE_HYBRID_RECONCILIATION, HYBRID_RECONCILIATION, LEXICAL_DENSE_HYBRID_RECONCILIATION,
    RETRIEVED_HYBRID_RECONCILIATION, get_agent_design,
)
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.semantic_evidence.comparison import _paired_bounds
from .architecture_baseline_api import (
    LEXICAL_DENSE_CHARACTERIZATION_ENV, ArchitectureBaselineRow, ArchitectureComparison,
    ArchitectureLeaderboard, LexicalDenseCharacterization, LexicalDenseRunInspection,
    _private_file, _require_private_directory, configured_architecture_leaderboard,
)
from .dense_experiment import ARMS
from .semantic_evidence_api import SealedSemanticProjection, SemanticScoreBounds

PAIRED_REPORT_SHA256 = '60740cbad7c8ee10e0a741d409cb8e547470cbb841c709a4bb7a9713a5b0efc4'
PROJECTION_SHA256 = '669fe037e08930a678d14f6c7519f118a7297585f1bdd61ee899acb93f233c87'
DENSE_PROJECTION_SHA256 = '91d47f97f200233bf71e6a1139f0f8e8cf87ea50dce85bd5b6783bafca9b9082'
EXPERIMENT_ID = '94f065b8cac2589093aff19f29688ec1'
CONTROL_DESIGNS = {
    'hybrid': HYBRID_RECONCILIATION, 'bm25': RETRIEVED_HYBRID_RECONCILIATION, 'dense': DENSE_HYBRID_RECONCILIATION,
}
CONTROL_LABELS = {'hybrid': 'Full-context Hybrid', 'bm25': 'BM25', 'dense': 'Dense'}
SEALED_PAIR_IDS = {
    frozenset((treatment, control)) for treatment, controls in (
        ('40d82ebd67565badb4cb4e0cff035512', (ARMS[0].hybrid, ARMS[0].bm25, 'dcf12dc5a66a50b7911b305bb892ddb6')),
        ('47bfe6c1cbe1552f9576aae68dc375e6', (ARMS[1].hybrid, ARMS[1].bm25, 'eeea6eb65cb351fe8293ab15fa7fa0ec')),
    ) for control in controls
}


class LexicalDenseLeaderboardCapsule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    dense_projection_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    paired_report_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    rows: tuple[ArchitectureBaselineRow, ArchitectureBaselineRow]


def read_paired_report(raw: bytes) -> dict:
    if checksum(raw) != PAIRED_REPORT_SHA256:
        raise ValueError('Lexical–dense paired report does not match the settled experiment')
    report = json.loads(raw)
    if report['status'] != 'canonical_settled' or set(report['arms']) != {'A', 'B'}:
        raise ValueError('Lexical–dense paired report requires both canonically settled Arms')
    return report


def append_lexical_dense_characterization(leaderboard: ArchitectureLeaderboard, directory: Path, *,
                                          dense_projection_sha256: str) -> ArchitectureLeaderboard:
    _require_private_directory(directory)
    raw = _private_file(directory, 'projection.json').read_bytes()
    if checksum(raw) != PROJECTION_SHA256 or json.loads(
            _private_file(directory, 'projection-sha256.json').read_bytes()) != PROJECTION_SHA256:
        raise ValueError('Lexical–dense characterization projection seal does not match')
    capsule = LexicalDenseLeaderboardCapsule.model_validate_json(raw)
    if (capsule.dense_projection_sha256 != dense_projection_sha256 or dense_projection_sha256 != DENSE_PROJECTION_SHA256
            or capsule.paired_report_sha256 != PAIRED_REPORT_SHA256):
        raise ValueError('Lexical–dense characterization requires its original sealed comparators and paired report')
    report = read_paired_report(_private_file(directory, 'paired-report.json').read_bytes())
    comparisons = _verified_comparisons(leaderboard, capsule, report)
    verdict = report['lexical_dense_q8']
    runs = tuple(_inspection(report['arms'][arm.name]) for arm in ARMS)
    status = LexicalDenseCharacterization.model_validate({
        'paired_report_sha256': capsule.paired_report_sha256, 'progression': verdict['outcome'],
        'failed_gates': verdict['failed'], 'inconclusive_gates': verdict['inconclusive'], 'runs': runs,
    })
    return ArchitectureLeaderboard.model_validate({
        **leaderboard.model_dump(), 'rows': [*leaderboard.rows, *capsule.rows],
        'comparisons': [*leaderboard.comparisons, *comparisons], 'lexical_dense_characterization': status,
    })


def read_sealed_semantic_comparison(left: str, right: str) -> SealedSemanticProjection | None:
    if frozenset((left, right)) not in SEALED_PAIR_IDS or not os.getenv(LEXICAL_DENSE_CHARACTERIZATION_ENV):
        return None
    board = configured_architecture_leaderboard()
    if board is None or board.lexical_dense_characterization is None:
        return None
    pair = next((row for row in board.comparisons if row.architecture == LEXICAL_DENSE_HYBRID_RECONCILIATION
                 and {row.left_run_id, row.right_run_id} == {left, right}), None)
    if pair is None:
        return None
    rows = {row.run_id: row for row in board.rows}
    before, after = rows[left].semantic, rows[right].semantic
    bounds = (pair.paired_bounds if left == pair.left_run_id else SemanticScoreBounds.model_validate(
        _paired_bounds(before.score_bounds.model_dump(), after.score_bounds.model_dump())))
    assert bounds is not None
    return SealedSemanticProjection(left_bounds=before.score_bounds, right_bounds=after.score_bounds,
        left_state=before.state, right_state=after.state, paired_bounds=bounds,
        paired_report_sha256=board.lexical_dense_characterization.paired_report_sha256)


def _verified_comparisons(board: ArchitectureLeaderboard, capsule: LexicalDenseLeaderboardCapsule,
                          report: dict) -> list[ArchitectureComparison]:
    known = {(row.arm, row.architecture): row for row in board.rows}
    incoming = {row.arm: row for row in capsule.rows}
    design = get_agent_design(LEXICAL_DENSE_HYBRID_RECONCILIATION).label
    if (set(incoming) != {'A', 'B'} or tuple(row.run_id for row in capsule.rows) != tuple(report['run_ids'])
            or {row.run_id for row in capsule.rows} & {row.run_id for row in board.rows}):
        raise ValueError('Lexical–dense characterization requires the two distinct settled Runs')
    comparisons = []
    for arm in ARMS:
        treatment = incoming[arm.name]
        arm_report = report['arms'][arm.name]['comparison']
        if (treatment.run_id != arm_report['run_id']
                or (treatment.architecture, treatment.version, treatment.label) != (design.id, design.version, design.name)
                or not arm_report['semantic_settled'] or treatment.semantic.campaign_stop is not None
                or treatment.semantic.state != arm_report['semantic_state']
                or treatment.qualified_graph.inputs != 34 or arm_report['condition_count'] != 35
                or treatment.operations.graph.origin_run_id != arm.discovery
                or treatment.operations.graph.model_dump(mode='json') != arm_report['operations']['lexical_dense']):
            raise ValueError('Lexical–dense row differs from the settled Run or frozen Discovery scope')
        _verify_scores(treatment, arm_report['scores']['lexical_dense'])
        for key, architecture in CONTROL_DESIGNS.items():
            control = known.get((arm.name, architecture))
            if (control is None or control.operations.graph.origin_run_id != arm.discovery
                    or _matter_scope(control) != _matter_scope(treatment)):
                raise ValueError('Lexical–dense comparisons require each same-arm retained Discovery and Condition scope')
            _verify_scores(control, arm_report['scores'][key])
            bounds = arm_report['deltas'][key]
            paired_bounds = SemanticScoreBounds.model_validate({
                    metric: {**value, 'determinate': value['lower'] == value['upper']}
                    for metric, value in bounds.items() if metric != 'qualified_graph_f1'})
            comparisons.append(ArchitectureComparison(arm=arm.name, architecture=design.id, left_run_id=control.run_id,
                right_run_id=treatment.run_id, shared_upstream=True, comparable=True, paired_bounds=paired_bounds))
    if {frozenset((row.left_run_id, row.right_run_id)) for row in comparisons} != SEALED_PAIR_IDS:
        raise ValueError('Lexical–dense comparisons differ from the retained treatment and control Runs')
    return comparisons


def _verify_scores(row: ArchitectureBaselineRow, committed: dict) -> None:
    scores = row.semantic.score_bounds.model_dump(mode='json')
    scores['qualified_graph_f1'] = {'lower': row.qualified_graph.f1, 'upper': row.qualified_graph.f1}
    for name, expected in committed.items():
        if any(Decimal(str(scores[name][edge])) != Decimal(str(expected[edge])) for edge in ('lower', 'upper')):
            raise ValueError('Sealed leaderboard scores differ from the paired report')


def _matter_scope(row: ArchitectureBaselineRow) -> dict[str, int]:
    return {matter.matter: matter.conditions for matter in row.matters}


def _inspection(arm: dict[str, Any]) -> LexicalDenseRunInspection:
    report = arm['comparison']
    coverage = arm['retrieval_summary']['coverage']['lexical_dense']
    return LexicalDenseRunInspection.model_validate({
        'run_id': report['run_id'], 'experiment_id': EXPERIMENT_ID,
        'availability': [{'comparator': label, **{key: report['availability'][control][key]
                         for key in ('newly_unavailable', 'newly_available')}} for control, label in CONTROL_LABELS.items()],
        'local_retrieval': [{'phase': phase, **{key: row[key] for key in
                            ('wall_seconds', 'matrix_builds', 'matrix_reuses', 'peak_process_mib')}}
                           for phase, row in sorted(arm['local_timing_summary'].items())],
        'proof_coverage': {'proof_targets': arm['retrieval_summary']['scope']['target_count'],
            'excerpts_complete': coverage['excerpt']['complete_targets'],
            'worker_quotations_complete': coverage['worker']['complete_targets'],
            'combined_complete': coverage['union']['complete_targets'],
            'u8_retrieved_reference_quotes': report['retrieval']['u8']['reference_quotes']['lexical_dense']['excerpt_quotes']},
    })

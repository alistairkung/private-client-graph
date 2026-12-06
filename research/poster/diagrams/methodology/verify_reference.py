"""Check poster counts and proof against frozen custody without provider calls."""

import argparse
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from benchmark_v3.replay_evidence import _verified_alternatives
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v4 import load_workload
from private_client_graph.research.semantic_evidence.reporting import EVIDENCE_PENALTY_WEIGHT

HERE = Path(__file__).resolve().parent
MATRIX_NAME = 'inventory-and-execution-matrix.json'


def require(actual, expected, field):
    if actual != expected:
        raise ValueError(f'Poster reference differs from frozen data for {field}')


def verify_custody(reference, workload):
    qualified = workload.qualified
    formal = [proof for row in qualified for proof in row.frozen.saved.sufficient_evidence]
    multi_source_count = 0
    for proof in formal:
        multi_source = all(len({member.source_id for member in route}) > 1 for route in proof.alternatives)
        require(proof.joint_only, multi_source, 'multi-Source classification')
        multi_source_count += multi_source
    actual = {
        'histories': len(workload.family_details),
        'conditions': len(qualified),
        'expected_relationships': sum(len(row.frozen.saved.truth.relationships) for row in qualified),
        'formal_targets': len(formal),
        'multi_source_targets': multi_source_count,
    }
    require(actual, reference['qualified'], 'qualified population')
    require(EVIDENCE_PENALTY_WEIGHT,
            Fraction(actual['formal_targets'], actual['expected_relationships']), 'F1 penalty weight')
    u8 = workload.roster.definition.consensus
    require({
        'sources': len(workload.inputs[-1].sources),
        'expected_relationships': len(workload.consensus_state.relationships),
        'blind_readers': u8.reviewer_count,
        'majority_threshold': u8.support_threshold,
    }, reference['u8'], 'U8 challenge')

    example = reference['proof']
    frozen = next(row.frozen for item, row in zip(workload.roster.inputs[:-1], qualified, strict=True)
                  if item.id == example['condition'])
    require(frozen.case_sha256, example['case_sha256'], 'proof key commitment')
    require(frozen.sources_sha256, example['sources_sha256'], 'ordered Source commitment')
    target = next(proof for proof in frozen.saved.sufficient_evidence if proof.edge == tuple(example['edge']))
    require(target.joint_only, True, 'multi-Source requirement')
    sources = {source.id: source for source in frozen.sources}
    routes = _verified_alternatives(target, {key: source.text for key, source in sources.items()})
    approved = set()
    for member in example['members']:
        source = sources[member['source_id']]
        require(source.title, member['title'], 'Source name')
        approved.add((source.id, member['quotation']))
    require(routes, [approved], 'sole sufficient proof route and verbatim Source members')


def verify_matrix(reference, workload, directory):
    raw = (directory / MATRIX_NAME).read_bytes()
    commitments = dict(line.split(maxsplit=1)[::-1] for line in (directory / 'SHA256SUMS').read_text().splitlines())
    require(checksum(raw), commitments[MATRIX_NAME], 'matrix commitment')
    expected_order = [item.id for item in workload.roster.inputs[:-1]]
    arms = defaultdict(list)
    for row in json.loads(raw)['run_matrix']:
        arms[(row['architecture'], row['version'])].append(row['arm'])
        require([entry['condition'] for entry in row['qualified_conditions']],
                expected_order, 'paired qualification roster')
        require(row['run_roster_result']['consensus']['inputs'], 1, 'challenge inputs in each arm')
    if not arms:
        raise ValueError('The matched matrix contains no Agent Designs')
    for design_arms in arms.values():
        require(sorted(design_arms), reference['arms'], 'matched arms per Agent Design')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--custody', required=True, type=Path)
    parser.add_argument('--matrix', required=True, type=Path, help='Directory of the sealed architecture matrix')
    args = parser.parse_args()
    reference = json.loads((HERE / 'reference.json').read_text(encoding='utf-8'))
    workload = load_workload(args.custody.resolve())
    verify_custody(reference, workload)
    verify_matrix(reference, workload, args.matrix)
    print('Verified the qualified cohort, B1 approved proof, U8 challenge and matched arms.')


if __name__ == '__main__':
    main()

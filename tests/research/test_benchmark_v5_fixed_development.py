"""Exercise the fixed cohort's native v5 path using substituted extraction responses."""
from dataclasses import replace

import pytest

from benchmark_v3.replay_manifest import SavedIdeal, VerifiedCondition, VerifiedFamily
from private_client_graph.models.source import Source
from private_client_graph.research.benchmark_v5 import fixed_development
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, continue_evaluation, preflight_evaluation, submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.snapshot import (
    SnapshotSelection, load_cases, publish_snapshot, verify_snapshot,
)
from private_client_graph.research.provider import ModelResponse


ROUTES = (
    (('terms', 'Trust terms name Marta Bell.'), ('minutes', 'The appointment was effective.')),
    (('appointment', 'Marta Bell accepted the office.'), ('register', 'Alder Trust has a new trustee.')),
)
BENEFICIARY = ('deed', 'Sam Bell is a beneficiary of Alder Trust.')


@pytest.fixture
def v4_archive(tmp_path, monkeypatch):
    custody = tmp_path / 'legacy'
    custody.mkdir(mode=0o700)
    shared = {'source': 'marta', 'type': 'trustee_of', 'target': 'trust', 'approved_evidence': []}
    ordinary = {'source': 'sam', 'type': 'beneficiary_of', 'target': 'trust',
                'approved_evidence': [BENEFICIARY[1]]}
    saved = SavedIdeal.model_validate({
        'condition': 'A0',
        'truth': {
            'entities': [{'id': 'marta', 'name': 'Marta Bell', 'type': 'person'},
                         {'id': 'sam', 'name': 'Sam Bell', 'type': 'person'},
                         {'id': 'trust', 'name': 'Alder Trust', 'type': 'trust'}],
            'relationships': [ordinary, shared],
        },
        'source_approval': {'relationships': [ordinary | {
            'approved_evidence': [_pair(BENEFICIARY)],
        }]},
        'ideal': {'relationships': []},
        'sufficient_evidence': [
            {'edge': ['Marta Bell', 'trustee_of', 'Alder Trust'], 'joint_only': True,
             'alternatives': [[_pair(pair) for pair in route] for route in ROUTES]},
        ],
    })
    pairs = [(identity, quote) for route in ROUTES for identity, quote in route]
    pairs.extend([BENEFICIARY, ('file', 'Coventry.'), ('letter', 'A letter.')])
    sources = [Source(id=identity, title=identity, text=quote) for identity, quote in pairs]
    condition = VerifiedCondition(saved, sources, 'a' * 64, 'b' * 64, {})
    family = VerifiedFamily('A', 'c' * 64, 'd' * 64, {'A0': condition}, {}, {}, set(), set())
    loads = []

    def load_admitted(path):
        loads.append(path)
        assert path == custody / 'admissions-2026-11-24' / 'ADMISSIONS.json'
        return {'A': family}

    monkeypatch.setattr(fixed_development, 'load_admitted_families', load_admitted)
    return custody, family, loads


def _pair(pair):
    source_id, supporting_text = pair
    return {'source_id': source_id, 'supporting_text': supporting_text}


def _selection(*case_ids):
    return SnapshotSelection(v4_development=case_ids, rationale='Prespecified reuse of development Cases')


def test_fixed_selection_filters_qualified_development_before_opening_private_custody(tmp_path, v4_archive):
    custody, _, loads = v4_archive
    for invalid in ('v4_u8', 'heldout', 'A0'):
        with pytest.raises(ValueError, match='qualified Benchmark v4 development Case IDs'):
            publish_snapshot(tmp_path, _selection(invalid), v4_custody=custody)
    assert not loads
    with pytest.raises(ValueError, match='without eligibility filters'):
        SnapshotSelection(v4_development=['v4_a0'], purpose='untouched', rationale='invalid')
    with pytest.raises(ValueError, match='one pinned portfolio'):
        SnapshotSelection(v4_development=['v4_a0'], case_ids=['case'], rationale='invalid')
    with pytest.raises(ValueError, match='distinct Case IDs'):
        _selection('v4_a0', 'v4_a0')
    assert 'v4_development' not in SnapshotSelection(case_ids=['case'], rationale='native').model_dump(mode='json')


def test_fixed_snapshot_reverifies_bound_legacy_commitments(tmp_path, v4_archive):
    custody, family, _ = v4_archive
    selection = _selection('v4_a0')
    with pytest.raises(ValueError, match='explicit private custody binding'):
        publish_snapshot(tmp_path, selection)
    snapshot = publish_snapshot(tmp_path, selection, v4_custody=custody)
    assert snapshot.weight.model_dump() == {'numerator': 1, 'denominator': 2}
    assert publish_snapshot(tmp_path, selection) == verify_snapshot(tmp_path, snapshot.digest) == snapshot
    case, = load_cases(tmp_path, snapshot)
    assert (case.case_id, case.setting, case.visibility) == ('v4_a0', 'A', 'development')

    family.conditions['A0'] = replace(family.conditions['A0'], case_sha256='e' * 64)
    with pytest.raises(ValueError, match='selection or qualification differs'):
        verify_snapshot(tmp_path, snapshot.digest)
    with pytest.raises(ValueError, match='admission commitment differs'):
        load_cases(tmp_path, snapshot)


def test_real_legacy_verifier_rejects_a_different_admission_register(tmp_path):
    register = tmp_path / 'admissions-2026-11-24' / 'ADMISSIONS.json'
    register.parent.mkdir(mode=0o700)
    register.write_text('{}')
    with pytest.raises(ValueError, match='Private admission register differs'):
        fixed_development.load_v4_development_cases(tmp_path, ('v4_a0',))


@pytest.mark.parametrize('members,expected', [(ROUTES[1], 1.0), ((ROUTES[0][0], ROUTES[1][1]), 0.0)])
def test_fixed_reference_uses_native_v5_graph_and_alternative_scoring(tmp_path, v4_archive, members, expected):
    custody, _, _ = v4_archive
    snapshot = publish_snapshot(tmp_path, _selection('v4_a0'), v4_custody=custody)
    plan = preflight_evaluation(tmp_path, EvaluationRequest(snapshot=snapshot.digest))
    assert not plan.run.inputs[0].truth.relationships
    identity = submit_evaluation(tmp_path, plan, request_key='fixed-legacy')

    def candidate(packet):
        assert [source.id for source in packet.sources] == [
            'terms', 'minutes', 'appointment', 'register', 'deed', 'file', 'letter',
        ]
        return ModelResponse(payload={'relationships': [
            {'source_name': 'Marta Bell', 'relationship_type': 'trustee_of', 'target_name': 'Alder Trust'} | _pair(pair)
            for pair in members
        ] + [
            {'source_name': 'Sam Bell', 'relationship_type': 'beneficiary_of', 'target_name': 'Alder Trust'}
            | _pair(BENEFICIARY),
        ]})

    result = continue_evaluation(tmp_path, identity, candidate)
    assert result.graph_f1 == 1.0
    assert result.proof_completion == expected
    assert result.annotation_numerator == 1 and result.annotation_denominator == 2
    assert result.reference_methodology == 'original_qualification'
    case, = result.cases
    assert not {'reviewer_families', 'adjudicator_family'} & case.keys()
    assert verify_evaluation(tmp_path, identity) == result

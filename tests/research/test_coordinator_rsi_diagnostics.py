import json
from types import SimpleNamespace

import httpx2
import pytest
from pydantic import ValidationError

from private_client_graph.models.source import Source
from private_client_graph.research.benchmark_v5.fixed_development import FixedDevelopmentCase, FixedDevelopmentReference
from private_client_graph.research.benchmark_v5.protected_rsi import runtime_digest
from private_client_graph.research.benchmark_v5.providers import (
    OpenRouter, ProviderResponse, construction_route, input_fits, packet_wire_input,
)
from private_client_graph.research.benchmark_v5.snapshot import AnnotationWeight, Snapshot, SnapshotSelection
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record
from private_client_graph.research.coordinator import rsi_diagnostics
from private_client_graph.research.coordinator.context import InspectRound, inspect_round
from private_client_graph.research.coordinator.deepseek_reasoning import DIRECT_ROUTE, _body
from private_client_graph.research.coordinator.rsi_campaign_turn import role_outcome
from private_client_graph.research.coordinator.rsi_diagnostics import (
    DevelopmentFailureRequest, development_failure_packet, development_failure_result,
)
from private_client_graph.rsi.execution import Admission


EDGE = ('Case One Person', 'trustee_of', 'Case One Trust')


def _scored_case(case_id, *, edge=EDGE):
    return {'case_id': case_id, 'outcome': 'scored', 'operational_failure': 'CASE-TRACE', 'tp': 1,
            'fn': [edge, *((f'Absent Person {index}', 'trustee_of', 'Case One Trust') for index in range(8))],
            'fp': [('Spurious Person', 'beneficiary_of', 'Case One Trust')],
            'proofs': [{'target_id': 'one-proof', 'edge': edge, 'multi_source': 'qualified',
                        'coverage_bounds': {'lower': 0.5, 'upper': 1.0}}]}


@pytest.fixture
def development(tmp_path, monkeypatch):
    snapshot = Snapshot(selection=SnapshotSelection(case_ids=('one', 'two'), rationale='owner-pinned'),
        roster=(('one', 'b' * 64), ('two', 'c' * 64)), weight=AnnotationWeight(numerator=2, denominator=2))
    policy = SimpleNamespace(mode='fixed', fixed_snapshot=snapshot.digest)
    study = SimpleNamespace(plan=SimpleNamespace(spec=SimpleNamespace(rsi_study=policy), route=construction_route()),
                            directory=tmp_path / 'coordinator', root=tmp_path, fixed_snapshot=lambda: snapshot)
    sources = tuple(Source(id=f'source-{number}', title='Case One Source',
                           text='é' * 900 + 'selected documentary proof') for number in range(8))
    one = FixedDevelopmentCase(case_id='one', setting='qualified', roster_sha256='d' * 64,
        condition_sha256='e' * 64, sources_sha256='f' * 64,
        reference=FixedDevelopmentReference(sources=sources, graph_edges=(EDGE,), proofs=()))
    two = one.model_copy(update={'case_id': 'two'})
    report = SimpleNamespace(run_id='baseline-run', snapshot=snapshot.digest,
        cases=(_scored_case('one'), _scored_case('two', edge=('SECOND CASE', 'trustee_of', 'PRIVATE'))),
        operations={'protected_rsi_graph': 'a' * 64, 'provider': 'RUN-TRACE'}, assessment={'targets': [
            {'id': 'one-proof', 'condition': 'one', 'edge': EDGE,
             'members': [{'source_id': 'source-7', 'text': 'selected documentary proof'}],
             'quotations': [{'source_id': 'source-7', 'text': 'PROVIDER TRACE UNMATCHED IN SOURCE'}],
             'provider': 'JUDGE-TRACE', 'invalid_response': 'INVALID-TRACE'},
            {'id': 'one-proof', 'condition': 'two', 'edge': EDGE,
             'members': [{'source_id': 'source-7', 'text': 'CASE TWO PRIVATE'}], 'quotations': []},
        ]})
    calls = []

    def replay(root, run_id):
        calls.append(run_id)
        assert root == tmp_path and run_id == 'baseline-run'
        return report

    runtime = Admission(candidate='a' * 40, parent=None, tree='b' * 40, image='c' * 64)
    publication = SimpleNamespace(snapshot=snapshot.digest, admission=runtime_digest(runtime), pair=None, live=None)
    monkeypatch.setattr(rsi_diagnostics, 'baseline_runtime', lambda _: runtime)
    monkeypatch.setattr(rsi_diagnostics, 'read_rsi_publication', lambda *_: publication)
    monkeypatch.setattr(rsi_diagnostics, 'evaluation_result', replay)
    monkeypatch.setattr(rsi_diagnostics, 'load_cases', lambda *_: (one, two))
    directory = study.directory / 'fixed-baseline'
    put_record(directory / 'baseline-run.json', {'run_id': 'baseline-run', 'publication': 'a' * 64})
    put_record(directory / 'baseline-result.json', {'run_id': 'baseline-run'})
    return study, snapshot, report, calls


def test_development_failure_packet_projects_one_case_without_traces(development):
    study, snapshot, _, calls = development
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    assert calls == ['baseline-run']
    assert packet.payload['snapshot'] == snapshot.digest
    evidence = packet.payload['evidence']
    assert evidence['missing_edge_count'] == 9
    assert len(evidence['missing_edges']) == 4
    assert evidence['missing_edges'][0]['edge'] == EDGE
    assert evidence['spurious_edges'][0]['edge'][0] == 'Spurious Person'
    gap, = evidence['proof_gaps']
    assert (gap['coverage_lower'], gap['coverage_upper']) == (0.5, 1.0)
    assert gap['reference_excerpt'] == {'source_id': 'source-7', 'text': 'selected documentary proof'}
    assert gap['attached_excerpt'] is None
    assert len(packet.payload['sources']) == 4
    assert packet.payload['source_count'] == 8
    assert len(packet.payload['sources'][0]['excerpt'].encode()) == 650
    for forbidden in ('TRACE', 'CASE TWO PRIVATE', 'SECOND CASE'):
        assert forbidden not in packet.model_dump_json()
    assert not packet.tools and packet.response_mode == 'json_schema'
    assert (packet.route.model, packet.route.provider) == (study.plan.route.model, study.plan.route.provider)
    assert packet.route.reservation < study.plan.route.reservation
    assert input_fits(packet, *packet_wire_input(packet))


def test_case_failure_evidence_matches_its_retained_role_observation(development):
    study, _, _, _ = development
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    observation = {'comparator': rsi_diagnostics.case_failure_evidence(_scored_case('one'))}
    result = role_outcome(packet, ProviderResponse(output={}), lambda *_: {'result': {'observation': observation}})

    assert result['result']['observation']['comparator']['proof_gaps'][0]['edge'] == list(EDGE)
    assert json.loads(json.dumps(result)) == result


def test_direct_analysis_wire_advertises_the_existing_analysis_bounds(development):
    study, _, _, _ = development
    study.plan.route = DIRECT_ROUTE
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    request = _body(packet)
    schema = json.loads(request['messages'][-1]['content'])['required_json_schema']
    fields = schema['properties']
    assert fields['limitation']['maxLength'] == 250
    assert fields['hypotheses']['maxItems'] == 2
    hypothesis = schema['$defs']['FailureHypothesis']['properties']
    for field in ('mechanism', 'rival', 'discriminator'):
        assert hypothesis[field]['maxLength'] == 250
    citations = hypothesis['evidence_ids']
    assert citations['minItems'] == 1
    assert citations['maxItems'] == 4
    failures = {'missing-1', 'missing-2', 'missing-3', 'missing-4', 'spurious-1', 'proof-1'}
    assert set(citations['contains']['enum']) == failures
    assert set(citations['items']['enum']) == failures | {'source-1', 'source-2', 'source-3', 'source-4'}
    assert citations['uniqueItems']
    assert 'at least one failure ID' in request['messages'][0]['content']
    assert '250 characters' in request['messages'][0]['content']

    lengths = ['x' * 250, 'y' * 251]
    analysis = {'hypotheses': [], 'limitation': lengths[0]}
    assert development_failure_result(packet, ProviderResponse(output=analysis))['status'] == 'analyzed'
    assert development_failure_result(packet, ProviderResponse(output=analysis | {
        'limitation': lengths[1]}))['status'] == 'invalid_analysis'


def test_direct_analysis_advertises_no_hypotheses_when_no_failures_were_reported(development):
    study, _, report, _ = development
    study.plan.route = DIRECT_ROUTE
    report.cases[0].update(fn=[], fp=[], proofs=[])
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    schema = json.loads(_body(packet)['messages'][-1]['content'])['required_json_schema']
    assert schema['properties']['hypotheses']['maxItems'] == 0


def test_diagnostic_rejects_unsettled_runs_and_foreign_cases_before_replay(development):
    study, _, _, calls = development
    with pytest.raises(ValidationError):
        DevelopmentFailureRequest.model_validate({'case_id': 'one', 'run_id': 'other-run'})
    with pytest.raises(ValueError, match='owner-pinned development roster'):
        development_failure_packet(study, DevelopmentFailureRequest(case_id='three'))
    (study.directory / 'fixed-baseline' / 'baseline-result.json').unlink()
    with pytest.raises(ValueError, match='Settle the original baseline'):
        development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    assert not calls


@pytest.mark.parametrize('integrity_field', ('snapshot', 'publication', 'roster'))
def test_diagnostic_rejects_a_baseline_outside_its_commitment(development, integrity_field):
    study, _, report, _ = development
    if integrity_field == 'snapshot':
        report.snapshot = '0' * 64
    elif integrity_field == 'publication':
        report.operations['protected_rsi_graph'] = '0' * 64
    else:
        report.cases = report.cases[:1]
    with pytest.raises(JournalIntegrityError, match='committed development run'):
        development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))


def test_diagnostic_rejects_repointed_receipts_to_a_paired_round(development):
    study, _, _, calls = development
    rsi_diagnostics.read_rsi_publication(None, None).pair = '3' * 64
    with pytest.raises(JournalIntegrityError, match='original, unpaired baseline publication'):
        development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    assert not calls


def test_unavailable_graph_is_a_delivery_failure(development):
    study, _, report, _ = development
    report.cases[0]['outcome'] = 'provider_failure'
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    assert packet.payload['evidence'] == {'delivery': {'id': 'delivery', 'outcome': 'provider_failure'},
                                         'missing_edges': [], 'spurious_edges': [], 'proof_gaps': []}


def test_annotation_and_diagnostic_output_are_bounded_and_validated(development):
    study, _, _, _ = development
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))
    hypothesis = {'mechanism': 'The extraction omitted a trustee', 'evidence_ids': ['missing-1', 'proof-1'],
                  'rival': 'An entity was merged', 'discriminator': 'Find that trustee under another label'}
    analysis = {'hypotheses': [hypothesis], 'limitation': 'Only one case'}
    response = ProviderResponse(output=analysis, raw_content='RAW RESPONSE', generation_id='INTERNAL ID')
    outcome = development_failure_result(packet, response)
    assert outcome['status'] == 'analyzed'
    assert outcome['analysis'] == analysis
    assert 'selected documentary proof' not in str(outcome)
    assert 'RAW RESPONSE' not in str(outcome) and 'INTERNAL ID' not in str(outcome)
    invalid = [response.model_copy(update={'finish_reason': 'length'}),
               response.model_copy(update={'output_error': 'duplicate_json_key'}),
               ProviderResponse(output=analysis | {'extra': 'hidden field'}),
               ProviderResponse(output=analysis | {'limitation': ' ' * 10}),
               ProviderResponse(output=analysis | {'limitation': 'a' * 251}),
               ProviderResponse(output=analysis | {'hypotheses': [hypothesis] * 3}),
               ProviderResponse(output=analysis | {'hypotheses': [hypothesis | {'evidence_ids': ['unknown']}]}),
               ProviderResponse(output=analysis | {'hypotheses': [hypothesis | {'evidence_ids': ['source-1']}]}),
               ProviderResponse(output=analysis | {'hypotheses': [hypothesis | {'evidence_ids': ['proof-1'] * 2}]})]
    for malformed in invalid:
        outcome = development_failure_result(packet, malformed)
        assert outcome['status'] == 'invalid_analysis'
        assert 'analysis' not in outcome
    assert development_failure_result(packet, None)['status'] == 'provider_attempt_unavailable'


@pytest.mark.parametrize('finish_reason,expected', (('stop', 'analyzed'), ('length', 'invalid_analysis')))
def test_development_analysis_uses_the_bound_openrouter_wire_request(development, monkeypatch, finish_reason, expected):
    study, _, _, _ = development
    packet = development_failure_packet(study, DevelopmentFailureRequest(case_id='one'))

    def substitute(url, *, json: dict, headers, timeout):
        assert url == 'https://openrouter.ai/api/v1/chat/completions'
        assert json['model'] == study.plan.route.model
        assert json['provider']['only'] == [study.plan.route.provider]
        assert not json['provider']['allow_fallbacks']
        assert json['reasoning'] == {'effort': 'low', 'exclude': True}
        assert json['max_tokens'] <= 1536
        assert json['response_format']['json_schema']['name'] == 'pcg_case_diagnose_development'
        assert json['response_format']['json_schema']['strict']
        assert 'tools' not in json
        request = httpx2.Request('POST', url)
        return httpx2.Response(200, request=request, json={
            'model': packet.route.model, 'provider': packet.route.provider, 'id': 'substituted-receipt',
            'choices': [{'message': {'content': content}, 'finish_reason': finish_reason}],
        })

    content = json.dumps({'hypotheses': [], 'limitation': 'One development Case'})
    monkeypatch.setattr(httpx2, 'post', substitute)
    response = OpenRouter('substitute')(packet)
    assert development_failure_result(packet, response)['status'] == expected


def test_fixed_round_read_includes_case_specific_architecture_errors(development):
    study, snapshot, _, _ = development
    path = study.directory / 'rounds' / 'round' / 'result.json'
    one = _scored_case('one')
    treatment = _scored_case('one') | {'fn': [], 'fp': [], 'proofs': []}
    put_record(path, {'snapshot': snapshot.digest, 'baseline': 'baseline-run', 'treatment': 'treatment-run',
                      'cases': [{'case_id': 'one'}], 'comparison': {'left': {'cases': [one]},
                                                                   'right': {'cases': [treatment]}}})
    result = inspect_round(study, InspectRound(round_id='round'))
    assert result['parent_failures']['missing_edges'][0]['edge'] == EDGE
    assert result['parent_failures']['spurious_edge_count'] == 1
    assert result['treatment_failures']['missing_edges'] == []
    assert result['treatment_failures']['spurious_edge_count'] == 0
    assert 'CASE-TRACE' not in str(result)

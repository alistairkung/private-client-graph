from copy import deepcopy

import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.providers import ProviderResponse

from test_benchmark_v5_case import DocumentaryProvider, request


_CONTRACT = 'pcg-v5-passage-contributions-v1'
_ROUTE = {'model': 'google/gemini-3.8-flash', 'provider': 'google-ai-studio', 'family': 'google'}
_NOTICE = 'The appointment took effect on signing.'


@pytest.mark.parametrize('multi_source', [False, True])
def test_paired_wire_routes_preserve_reference_and_replay(tmp_path, multi_source):
    def provider(packet):
        response = DocumentaryProvider()(packet)
        if multi_source and packet.stage == 'design':
            response.output['sources'].append({
                'id': 'notice', 'participant': 'Trustees', 'date': '2025-01-02',
                'purpose': 'confirm the effective appointment', 'known_facts': [_NOTICE],
            })
        elif multi_source and packet.stage == 'author' and _NOTICE in packet.payload['known_facts']:
            response.output.update(title='Notice', text=_NOTICE)
        elif packet.stage == 'adjudicate':
            output = response.output
            ruling = output['rulings'][0]
            route = ruling['alternatives'][0]
            if multi_source:
                output['inspected_sources'].append('notice')
                ruling['single_source_check'] = 'complete_no_alternative'
                route['members'].append({'source_id': 'notice', 'quote': _NOTICE})
                route['contributions'].append('Confirms the effective appointment date.')
            if paired:
                schema = packet.output_schema
                assert packet.response_mode == 'json_schema'
                assert schema['$defs']['PassageContribution']['required'] == ['citation', 'contribution']
                assert schema['$defs']['PairedAlternative']['required'] == ['members']
                assert schema['$defs']['PairedAlternative']['additionalProperties'] is False
                ruling['alternatives'] = [{'members': [
                    {'citation': citation, 'contribution': contribution}
                    for citation, contribution in zip(route['members'], route['contributions'], strict=True)
                ]}]
        return response

    references = []
    for paired in (False, True):
        root = tmp_path / f'paired-{paired}'
        profile = {'adjudicator': _ROUTE}
        if paired:
            profile['adjudication_contract'] = _CONTRACT
        plan = preflight_case(request(qualification=profile))
        assert ('adjudication_contract' in plan.request.qualification.model_dump()) == paired
        identity = submit_case(root, plan, request_key='same-history')
        result = continue_case(root, identity, provider)
        assert result.admission is not None, result.reason
        reference = result.admission.reference
        assert reference.proofs[0].multi_source == ('qualified' if multi_source else 'single_source_alternative')
        assert verify_case(root, identity) == result
        references.append(reference)
    assert references[0] == references[1]


@pytest.mark.parametrize(('invalid', 'error'), [
    ('legacy_arrays', 'Extra inputs are not permitted'),
    ('missing_contribution', 'Field required'),
    ('empty_contribution', 'String should match pattern'),
    ('unverified_passage', 'distinct exact inspected members'),
    ('duplicate_passage', 'distinct exact inspected members'),
    ('unsupported_route', 'Only supported propositions may have approved alternatives'),
])
def test_paired_wire_rejects_invalid_associations_without_an_extra_dispatch(tmp_path, invalid, error):
    adjudications = []

    def provider(packet):
        response = DocumentaryProvider()(packet)
        if packet.stage != 'adjudicate':
            return response
        adjudications.append(packet)
        output = deepcopy(response.output)
        ruling = output['rulings'][0]
        route = ruling['alternatives'][0]
        citation = route['members'][0]
        member = {'citation': citation, 'contribution': 'Operative appointment.'}
        if invalid == 'legacy_arrays':
            route['members'].append(citation)
        else:
            ruling['alternatives'] = [{'members': [member]}]
            if invalid == 'missing_contribution':
                del member['contribution']
            elif invalid == 'empty_contribution':
                member['contribution'] = '  '
            elif invalid == 'unverified_passage':
                member['citation'] = {**citation, 'quote': 'An unverified paraphrase.'}
            elif invalid == 'duplicate_passage':
                ruling['alternatives'][0]['members'].append(deepcopy(member))
            elif invalid == 'unsupported_route':
                ruling['decision'] = 'not_established'
        return ProviderResponse(output=output, finish_reason='stop')

    plan = preflight_case(request(qualification={'adjudicator': _ROUTE, 'adjudication_contract': _CONTRACT}))
    identity = submit_case(tmp_path, plan, request_key='invalid-paired-route')
    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert result.admission is None
    assert error in result.reason
    assert len(adjudications) == 1
    assert verify_case(tmp_path, identity) == result


def test_paired_wire_requires_the_native_evidence_route():
    with pytest.raises(ValueError, match='require the committed native Evidence adjudicator'):
        preflight_case(request(qualification={'adjudication_contract': _CONTRACT}))


@pytest.mark.parametrize('role', ['designer', 'author', 'reviewer'])
def test_paired_wire_requires_independent_adjudicator(role):
    profile = {'adjudication_contract': _CONTRACT, 'adjudicator': _ROUTE}
    if role == 'reviewer':
        profile['seats'] = [{'id': 'r1', 'route': _ROUTE}]
        profile['threshold'] = 1
    else:
        profile[role] = _ROUTE
    with pytest.raises(ValueError, match='native Evidence adjudicator to be independent'):
        preflight_case(request(qualification=profile))

from decimal import Decimal
import json

import pytest

from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.contracts import preferred_qualification
from private_client_graph.research.benchmark_v5.diagnostic_continuation import prepare, run, verify
from private_client_graph.research.benchmark_v5.providers import OpenRouter, ProviderResponse

from test_benchmark_v5_case import DocumentaryProvider, request


def action(tool, **fields):
    return ProviderResponse(output={'reflection': 'Use the retained review.', 'action': {'tool': tool, **fields}})


@pytest.fixture
def parent(tmp_path):
    return _make_parent(tmp_path)


def _make_parent(tmp_path, *, paired=False):
    root = tmp_path / 'history'
    profile = preferred_qualification().model_copy(update={
        'max_sources': 1, 'adjudication_contract': 'pcg-v5-passage-contributions-v1' if paired else None,
    })
    plan = preflight_case(request(
        qualification=profile,
        limits={'repairs': 0, 'tool_execution': {'stages': ['review'], 'model_turns': 1}},
    ))
    identity = submit_case(root, plan, request_key='parent')
    reviews = 0

    def provider(packet):
        nonlocal reviews
        if packet.stage == 'review' and 'task' in packet.payload:
            return action('inspect')
        answer = DocumentaryProvider()(packet)
        if packet.stage == 'review':
            reviews += 1
            if reviews == 1:
                answer.output['relationships'][0]['routes'][0]['members'][0]['quote'] += ' (abridged)'
            if reviews == 2:
                answer.output['unresolved'] = ['An unsigned note raises an immaterial timing question.']
        return answer

    outcome = continue_case(root, identity, provider)
    assert outcome.disposition == 'diagnostic_only'
    return root, identity


def test_legacy_diagnostic_rejects_paired_adjudication_before_authorization(tmp_path):
    history, identity = _make_parent(tmp_path, paired=True)
    with pytest.raises(ValueError, match='requires the original adjudication contract'):
        prepare(history, identity, 'r1')


def test_diagnostic_continuation_reuses_only_the_seed_and_keeps_parent_unchanged(tmp_path, parent):
    history, identity = parent
    root = tmp_path / 'diagnostic'
    plan = prepare(history, identity, 'r1')
    folder = history / 'v5-cases' / identity
    original = {p: p.read_bytes() for p in folder.rglob('*.json')}
    stages = []

    def provider(packet):
        stages.append(packet.stage)
        if packet.stage == 'review':
            ctx = packet.payload['task']
            assert ctx['prior_actions'][0]['tool'] == 'inspect'
            assert ctx['diagnostic']['kind'] == 'quotation'
            assert str(ctx['draft']).count('(abridged)') == 1
            assert set(packet.payload['original_input']) == {'sources', 'cutoff', 'ontology'}
            if stages == ['review']:
                return action('consolidate')
            assert ctx['feedback']['status'] == 'rejected'
            return action('correct_quotations', edits=[{
                'path': ['relationships', 0, 'routes', 0, 'members', 0],
                'selection': {'source_id': 'deed', 'start': 0,
                              'end': len('Marta Bell is trustee of Alder Trust.')},
            }])
        if packet.stage == 'search_plan':
            return ProviderResponse(output={'terms': ['Marta Bell']})
        if packet.stage == 'triage':
            return ProviderResponse(output={'reason': 'No material objection.', 'dispositions': [
                {'issue_id': issue['id'], 'decision': 'immaterial', 'reason': 'Ancillary note.'}
                for issue in packet.payload['issues']]})
        return DocumentaryProvider()(packet)

    result = run(root, history, plan, 'diagnostic', provider)
    assert stages == ['review', 'review', 'search_plan', 'adjudicate', 'triage']
    assert result['disposition'] == 'qualified_diagnostic'
    assert result['reference']['votes'][0]['counts']['support'] == 5
    assert len(result['reference']['proofs']) == 1
    assert result['attempts'] == 5
    assert Decimal(result['reserved_usd']) == Decimal('0.460800')
    assert verify(root, history, result['id']) == result
    assert run(root, history, plan, 'diagnostic', lambda _: pytest.fail('Reissued request')) == result
    assert all(path.read_bytes() == contents for path, contents in original.items())
    assert not (root / 'v5-admissions').exists()


def test_exhaustion_reserves_downstream_capacity_and_prevents_dispatch(tmp_path, parent):
    history, identity = parent
    plan = prepare(history, identity, 'r1')
    calls = []

    def provider(packet):
        calls.append(packet.stage)
        return action('inspect')

    root = tmp_path / 'diagnostic'
    result = run(root, history, plan, 'exhaustion', provider)
    assert calls == ['review'] * 6
    assert result['disposition'] == 'incomplete_panel'
    assert result['reference'] is None
    assert result['attempts'] == 6
    assert verify(root, history, result['id']) == result


def test_parent_receipt_changed_before_dispatch_fails_closed(tmp_path, parent):
    history, identity = parent
    plan = prepare(history, identity, 'r1')
    path = history / 'v5-cases' / identity / 'attempts' / 'r0-review-r2.terminal.json'
    path.write_bytes(path.read_bytes() + b' ')
    with pytest.raises(ValueError, match='receipt|commitment'):
        run(tmp_path/'diagnostic', history, plan, 'damaged', lambda _: pytest.fail('Dispatched unverified request'))


def test_six_reviewer_turns_leave_one_protected_correction_for_each_judge(tmp_path, parent):
    history, identity = parent
    plan = prepare(history, identity, 'r1')
    calls = []
    text = 'Marta Bell is trustee of Alder Trust.'
    selection = {'source_id': 'deed', 'start': 0, 'end': len(text)}
    triage = {}

    def provider(packet):
        role = packet.stage
        calls.append(role)
        if role == 'review':
            if len(calls) < 6:
                return action('inspect')
            return action('correct_quotations', edits=[{
                'path': ['relationships', 0, 'routes', 0, 'members', 0], 'selection': selection,
            }])
        if role == 'search_plan':
            return ProviderResponse(output={'terms': []})
        if 'task' in packet.payload:
            assert packet.payload['task']['turns_remaining'] == 1
            if role == 'adjudicate':
                return action('correct_quotations', edits=[{
                    'path': ['rulings', 0, 'support', 0], 'selection': selection,
                }])
            return action('restore_structure', artifact_json=json.dumps({**triage, 'reason': 'Scope retained.'}))
        if role == 'triage':
            triage['dispositions'] = [{'issue_id': issue['id'], 'decision': 'immaterial', 'reason': 'Ancillary.'}
                                      for issue in packet.payload['issues']]
            return ProviderResponse(output=triage)
        response = DocumentaryProvider()(packet)
        response.output['rulings'][0]['support'] = [{'source_id': 'deed', 'quote': 'Abridged'}]
        return response

    root = tmp_path / 'diagnostic'
    result = run(root, history, plan, 'full-budget', provider)
    assert calls == ['review'] * 6 + ['search_plan', 'adjudicate', 'adjudicate', 'triage', 'triage']
    assert result['attempts'] == 11
    assert Decimal(result['reserved_usd']) == Decimal('1.062912')
    assert result['disposition'] == 'qualified_diagnostic'
    assert verify(root, history, result['id']) == result


def test_live_diagnostic_cannot_dispatch_without_separate_authority(tmp_path, parent):
    history, identity = parent
    root = tmp_path / 'diagnostic'
    plan = prepare(history, identity, 'r1')
    with pytest.raises(ValueError, match='separate authority'):
        run(root, history, plan, 'unauthorized', OpenRouter('unused'))
    assert not root.exists()

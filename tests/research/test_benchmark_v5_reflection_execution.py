"""Case lifecycle regressions using native tool arrays from sealed DeepSeek receipts."""
import json
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from private_client_graph.research.benchmark_v5 import storage
from private_client_graph.research.benchmark_v5.case import cancel_case, continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.contracts import preferred_qualification
from private_client_graph.research.benchmark_v5.providers import OpenRouter, ProviderResponse, construction_route, packet_wire_input
from private_client_graph.research.benchmark_v5.storage import LiveAuthority, read_record
from private_client_graph.research.live_accounting import initialize_task, task_state

from test_benchmark_v5_case import DocumentaryProvider, request
from test_benchmark_v5_objective_case import utility


_FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/v5_deepseek_reflection_tools.json'
_PROOF = 'Marta Bell is trustee of Alder Trust.'
_DRAFT = {'S1': _PROOF + '\n' + 'a' * 900, 'S2': 'Dated authority received.', 'S3': 'The deed was filed.'}


def retained(key):
    return ProviderResponse.model_validate(json.loads(_FIXTURE.read_text())[key])


def function(name, **arguments):
    return {'type': 'function', 'function': {'name': name, 'arguments': json.dumps(arguments)}}


def calls(*entries):
    return ProviderResponse(output={}, finish_reason='tool_calls', tool_calls=list(entries))


def start_case(tmp_path, *, designer='deepseek-v4-pro', maximum=3, turns=3, native=True,
               authority=None, limits=None):
    profile = preferred_qualification().model_copy(update={'designer': construction_route(designer), 'max_sources': 3})
    policy = {'draft_turns': turns, 'draft_repairs': 1}
    if maximum is not None:
        policy['execution'] = {'max_inspections': maximum}
    plan = preflight_case(request(brief=None, qualification=profile, coordination={'reflection': policy}, limits={
        'attempts': 80, 'max_usd': 30, 'repairs': 0, 'native_construction': native,
        'total_input_tokens': 5_000_000, 'total_output_tokens': 2_000_000, **(limits or {}),
    }))
    identity = submit_case(tmp_path, plan, request_key='reflection', authority=authority(plan) if authority else None)
    return plan, identity


class DocumentaryFixture:
    def __init__(self, reflection, sources=None):
        self.reflection = reflection
        self.sources = sources or _DRAFT
        self.packets = []

    def __call__(self, packet):
        self.packets.append(packet)
        if packet.stage == 'reflect':
            return self.reflection(packet)
        if packet.stage == 'coordinate':
            assert 'reflection_execution' not in packet.payload
            return calls(function('accept', rationale='Independent qualification completed.'))
        if packet.stage == 'utility':
            return utility()
        if packet.stage == 'search_plan':
            return ProviderResponse(output={'terms': ['Marta Bell']})
        if packet.stage == 'author':
            key = packet.payload['participant']
            return ProviderResponse(output={'title': key, 'text': self.sources[key]})
        original = DocumentaryProvider()(packet).output
        if packet.stage == 'design':
            brief = original['sources'][0]
            original['sources'] = [{**brief, 'id': key, 'participant': key} for key in self.sources]
            if requirements := packet.payload.get('essential_documents'):
                original['essential_sources'] = [{'requirement': key, 'source_id': 'S1'} for key in requirements]
        elif packet.stage in {'review', 'adjudicate'}:
            original = json.loads(json.dumps(original).replace('"deed"', '"S1"'))
        return ProviderResponse(output=original)


def accept():
    return calls(function('accept', rationale='Draft ready for independent qualification.'))


def test_retained_deepseek_reads_accept_one_ordered_batch_and_complete_a_case(tmp_path):
    plan, identity = start_case(tmp_path)
    assert plan.request.coordination.reflection.execution.max_inspections == 3
    first = retained('three_inspections')
    observed = []

    def reflect(packet):
        assert packet_wire_input(packet)[1]['tool_choice'] == 'auto'
        if not packet.payload['feedback']:
            return first
        observed.extend(packet.payload['feedback']['results'])
        return accept()

    fixture = DocumentaryFixture(reflect)
    result = continue_case(tmp_path, identity, fixture)
    assert result.disposition == 'admitted'
    assert result.objective_outcome.status == 'completed'
    assert [(row['index'], row['result']['source_id']) for row in observed] == [(0, 'S2'), (1, 'S1'), (2, 'S3')]
    assert [row['result']['text'] for row in observed] == [_DRAFT[key][:800] for key in ('S2', 'S1', 'S3')]
    assert all(row['result']['passage_id'] for row in observed)
    assert result.attempts == len(fixture.packets)
    assert sum(packet.stage == 'reflect' for packet in fixture.packets) == 2
    assert sum(packet.stage == 'review' for packet in fixture.packets) == 5
    assert verify_case(tmp_path, identity) == result


def test_bounded_rate_limit_retry_preserves_the_native_reflection_turn(tmp_path, monkeypatch):
    _, identity = start_case(tmp_path, turns=1)
    observed_at = 1800000000
    retry_after = format_datetime(datetime.fromtimestamp(observed_at + 3, timezone.utc), usegmt=True)
    waits = []
    monkeypatch.setattr(storage, 'time', SimpleNamespace(time=lambda: observed_at, sleep=waits.append,
                                                         perf_counter=lambda: 1000))
    monkeypatch.setattr(storage, 'uniform', lambda _min, _max: 0.5)
    packets = []

    def reflect(packet):
        packets.append(packet)
        if len(packets) == 1:
            request = httpx2.Request('POST', 'https://openrouter.ai/api/v1/chat/completions')
            response = httpx2.Response(429, request=request, headers={'Retry-After': retry_after},
                                       json={'error': {'code': 429, 'metadata': {'provider_name': 'DeepInfra'}}})
            response.raise_for_status()
        return accept()

    fixture = DocumentaryFixture(reflect)
    result = continue_case(tmp_path, identity, fixture)
    assert result.disposition == 'admitted'
    assert len(packets) == 2 and packets[0] == packets[1]
    attempts = tmp_path / 'v5-cases' / identity / 'attempts'
    assert [path.name for path in attempts.glob('r0-reflect-*.decision.json')] == ['r0-reflect-1.decision.json']
    receipt = read_record(attempts / 'r0-reflect-1.result.json')
    assert receipt['provider_error']['retry_after_seconds'] == 3
    assert receipt['provider_error']['provider_name'] == 'deepinfra'
    assert verify_case(tmp_path, identity) == result
    assert waits == [3.5]


def test_retained_five_terms_are_corrected_on_the_next_authorized_turn(tmp_path):
    _, identity = start_case(tmp_path)
    failure = retained('five_terms')
    observations = []

    def reflect(packet):
        feedback = packet.payload['feedback']
        if not feedback:
            return failure
        observations.append(feedback)
        if feedback['status'] == 'rejected':
            assert feedback['errors'][0]['path'] == ['tool_calls', 0, 'arguments', 'terms']
            assert feedback['errors'][0]['code'] == 'too_long'
            assert feedback['latest_rejected_submission']['tool_calls'] == failure.tool_calls
            return calls(function('search_sources', rationale='Find the filed deed.', terms=['deed']))
        assert feedback['status'] == 'investigated'
        return accept()

    fixture = DocumentaryFixture(reflect)
    result = continue_case(tmp_path, identity, fixture)
    assert result.disposition == 'admitted'
    assert [row['status'] for row in observations] == ['rejected', 'investigated']
    assert sum(packet.stage == 'reflect' for packet in fixture.packets) == 3
    assert result.attempts == len(fixture.packets)
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize(('second', 'code', 'tail'), [
    (function('accept', rationale='Ready'), 'singleton_required', ['function', 'name']),
    (function('repair_draft', rationale='Adjust one file.', findings=[{'source_id': 'S3', 'reason': 'Date'}], briefs=[]),
     'singleton_required', ['function', 'name']),
    (function('verify_construction', rationale='Verify the draft.'), 'unavailable_tool', ['function', 'name']),
    (function('invented_tool', rationale='Read.'), 'unavailable_tool', ['function', 'name']),
    (function('inspect_source', rationale='Read.', source_id='S2'), 'missing', ['arguments', 'offset']),
    (function('inspect_source', rationale='Read.', source_id='S2', offset=-1),
     'greater_than_equal', ['arguments', 'offset']),
    (function('inspect_source', rationale='Read.', source_id='S2', offset='0'),
     'int_type', ['arguments', 'offset']),
    (function('inspect_source', rationale='Read.', source_id='missing', offset=0),
     'unknown_source', ['arguments', 'source_id']),
    (function('inspect_source', rationale='Read.', source_id='S2', offset=99999),
     'source_offset', ['arguments', 'offset']),
])
def test_rejects_entire_mixed_or_invalid_batch_before_running_a_read(tmp_path, monkeypatch, second, code, tail):
    _, identity = start_case(tmp_path)
    forbid_reads(monkeypatch)
    bad = calls(retained('three_inspections').tool_calls[0], second)

    def reflect(packet):
        feedback = packet.payload['feedback']
        if not feedback:
            return bad
        assert feedback['status'] == 'rejected'
        assert [(err['code'], err['path']) for err in feedback['errors']] == [(code, ['tool_calls', 1, *tail])]
        assert feedback['latest_rejected_submission']['tool_calls'] == bad.tool_calls
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize(('count', 'maximum'), [(0, 3), (4, 3), (3, 2)])
def test_reflection_count_and_configured_ceiling_reject_before_execution(tmp_path, monkeypatch, count, maximum):
    _, identity = start_case(tmp_path, maximum=maximum)
    forbid_reads(monkeypatch)
    invalid = calls(*([retained('three_inspections').tool_calls[0]] * count))

    def reflect(packet):
        assert packet.payload['reflection_execution']['max_inspections'] == maximum
        assert f'up to {maximum} independent inspect_source calls' in packet.prompt
        feedback = packet.payload['feedback']
        if not feedback:
            return invalid
        assert feedback['errors'] == [{
            'path': ['tool_calls'], 'code': 'tool_call_count',
            'message': f'Received {count} calls. Return one action or up to {maximum} inspect_source calls',
        }]
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


def test_duplicate_keys_and_missing_arguments_are_reported_together(tmp_path, monkeypatch):
    _, identity = start_case(tmp_path)
    forbid_reads(monkeypatch)
    duplicate = function('inspect_source')
    duplicate['function']['arguments'] = '{"source_id":"S1","source_id":"S2","offset":0,"rationale":"Read"}'
    invalid = calls(retained('three_inspections').tool_calls[0], duplicate,
                    function('inspect_source', source_id='S2', offset=0))

    def reflect(packet):
        feedback = packet.payload['feedback']
        if not feedback:
            return invalid
        assert [(err['code'], err['path']) for err in feedback['errors']] == [
            ('duplicate_json_key', ['tool_calls', 1, 'arguments']),
            ('missing', ['tool_calls', 2, 'arguments', 'rationale']),
        ]
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


def forbid_reads(monkeypatch):
    from private_client_graph.research.benchmark_v5.artifact_tools import ArtifactTools, ReadSource

    apply = ArtifactTools.apply

    def forbidden(self, action, *args):
        if isinstance(action, ReadSource):
            pytest.fail('Rejected reflection must not execute even its first read')
        return apply(self, action, *args)

    monkeypatch.setattr(ArtifactTools, 'apply', forbidden)


@pytest.mark.parametrize('expanded', [False, True])
def test_combined_result_has_to_fit_an_authorized_context_tier(tmp_path, monkeypatch, expanded):
    if not expanded:
        forbid_reads(monkeypatch)
    _, identity = start_case(tmp_path, limits={'input_context': {}} if expanded else None)
    large = {key: text + '\n' + 'x' * 6000 for key, text in _DRAFT.items()}

    def reflect(packet):
        feedback = packet.payload['feedback']
        if not feedback:
            return retained('three_inspections')
        if expanded:
            assert feedback['status'] == 'observed'
            assert [len(row['result']['text']) for row in feedback['results']] == [800] * 3
        else:
            assert feedback['errors'][0]['code'] == 'result_context_limit'
            assert 'results' not in feedback
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect, large))
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


def test_oversize_rejected_submission_retains_raw_receipt_and_compact_feedback(tmp_path, monkeypatch):
    _, identity = start_case(tmp_path)
    forbid_reads(monkeypatch)
    proposal = calls(function('unavailable', rationale='x' * 32768))

    def reflect(packet):
        feedback = packet.payload['feedback']
        if not feedback:
            return proposal
        assert feedback['submission_omitted_for_context'] is True
        assert 'latest_rejected_submission' not in feedback
        assert feedback['response_slot'] == 'r0-reflect-1'
        assert feedback['errors'][0]['code'] == 'unavailable_tool'
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    attempts = tmp_path / 'v5-cases' / identity / 'attempts'
    assert read_record(attempts / 'r0-reflect-1.result.json')['response']['tool_calls'] == proposal.tool_calls
    assert read_record(attempts / 'r0-reflect-1.decision.json')['rejection']['latest_rejected_submission']['tool_calls'] == proposal.tool_calls
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


def test_correction_uses_the_same_reflection_turn_allowance(tmp_path, monkeypatch):
    _, identity = start_case(tmp_path, turns=2)
    forbid_reads(monkeypatch)
    fixture = DocumentaryFixture(lambda _: retained('five_terms'))
    result = continue_case(tmp_path, identity, fixture)
    assert result.disposition == 'failed' and 'pre-freeze decision limit' in result.reason
    assert [p.stage for p in fixture.packets] == ['design', 'author', 'author', 'author', 'reflect', 'reflect']
    assert result.attempts == 6
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize('timing', ['before_dispatch', 'after_response', 'after_prior_batch'])
def test_cancellation_orders_receipts_and_prevents_pending_reads(tmp_path, monkeypatch, timing):
    from private_client_graph.research.benchmark_v5.artifact_tools import ArtifactTools, ReadSource

    _, identity = start_case(tmp_path)
    seen = []
    read = ArtifactTools.apply

    def observe(self, action, *args):
        if isinstance(action, ReadSource):
            seen.append(action.source_id)
        return read(self, action, *args)

    monkeypatch.setattr(ArtifactTools, 'apply', observe)
    if timing == 'before_dispatch':
        cancel_case(tmp_path, identity)

    def reflect(packet):
        if timing == 'after_response' or packet.payload['feedback']:
            cancel_case(tmp_path, identity)
        return retained('three_inspections')

    fixture = DocumentaryFixture(reflect)
    result = continue_case(tmp_path, identity, fixture)
    expected = ['S2', 'S1', 'S3'] if timing == 'after_prior_batch' else []
    assert seen == expected
    assert result.disposition == 'cancelled'
    assert result.attempts == {'before_dispatch': 0, 'after_response': 5, 'after_prior_batch': 6}[timing]
    assert not any(packet.stage == 'review' for packet in fixture.packets)
    assert verify_case(tmp_path, identity) == result
    assert seen == expected * 2


class RecordedOpenRouter(OpenRouter):
    def __init__(self, fixture):
        super().__init__('fixture-only')
        self.fixture = fixture

    def __call__(self, packet):
        return self.fixture(packet)


@pytest.mark.parametrize('restriction', ['attempts', 'dollars', 'tokens'])
def test_correction_cannot_spend_protected_qualification_capacity(tmp_path, monkeypatch, restriction):
    forbid_reads(monkeypatch)
    task = initialize_task(tmp_path, 'Fixture for protected capacity')
    bound = {
        'attempts': {'attempts': 17},
        'dollars': {'max_usd': '2.939904'},
        'tokens': {'total_output_tokens': 280576},
    }[restriction]
    _, identity = start_case(tmp_path, limits=bound, authority=lambda p: LiveAuthority(
        plan_digest=p.digest, task_cap=80, approval_reference='Provider-free fixture', staged_completion=True))
    fixture = DocumentaryFixture(lambda _: retained('five_terms'))
    result = continue_case(tmp_path, identity, RecordedOpenRouter(fixture))
    assert result.disposition == 'limits_reached'
    assert [p.stage for p in fixture.packets] == ['design', 'author', 'author', 'author', 'reflect']
    assert task_state(Path(task['ledger']))['used'] == result.attempts == 5
    assert verify_case(tmp_path, identity) == result


def test_batch_and_correction_share_the_case_attempt_ledger(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import httpx2

    task = initialize_task(tmp_path, 'One Case ledger with reflection actions')
    _, identity = start_case(tmp_path, authority=lambda p: LiveAuthority(
        plan_digest=p.digest, task_cap=80, approval_reference='Provider-free fixture'))

    def reflect(packet):
        status = packet.payload['feedback'].get('status')
        if not status:
            return retained('five_terms')
        return retained('three_inspections') if status == 'rejected' else accept()

    fixture = DocumentaryFixture(reflect)

    class ReflectionTransport(RecordedOpenRouter):
        def __call__(self, packet):
            if packet.stage != 'reflect':
                return super().__call__(packet)
            fixture.packets.append(packet)
            return OpenRouter.__call__(self, packet)

    def post(url, **kwargs):
        wire = kwargs['json']
        assert wire['tool_choice'] == 'auto' and wire['provider']['only'] == ['deepinfra/fp8']
        assert wire['reasoning']['effort'] == 'high' and not wire['provider']['allow_fallbacks']
        assert all(tool['function']['strict'] for tool in wire['tools'])
        payload = json.loads(wire['messages'][1]['content'])['documentary_input']
        response = reflect(SimpleNamespace(payload=payload))
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'model': wire['model'], 'provider': 'DeepInfra', 'id': f'fixture-{len(fixture.packets)}',
            'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': response.tool_calls}}],
            'usage': {'prompt_tokens': 300, 'completion_tokens': 100, 'cost': '0.001',
                      'completion_tokens_details': {'reasoning_tokens': 50}},
        })

    monkeypatch.setattr(httpx2, 'post', post)
    result = continue_case(tmp_path, identity, ReflectionTransport(fixture))
    assert result.disposition == 'admitted'
    reservations = list((Path(task['ledger']) / 'reservations').glob('*.json'))
    assert len(reservations) == result.attempts == len(fixture.packets)
    assert [read_record(p)['attempt_id'] for p in sorted(reservations) if '-reflect-' in p.name] == [
        'r0-reflect-1', 'r0-reflect-2', 'r0-reflect-3',
    ]
    assert verify_case(tmp_path, identity) == result
    assert len(list((Path(task['ledger']) / 'reservations').glob('*.json'))) == result.attempts


@pytest.mark.parametrize('maximum', [None, 3])
def test_gpt_55_single_action_still_qualifies_with_and_without_opt_in(tmp_path, maximum):
    _, identity = start_case(tmp_path, designer='gpt-5.5', maximum=maximum)

    def reflect(packet):
        assert packet_wire_input(packet)[1]['tool_choice'] == 'required'
        assert ('reflection_execution' in packet.payload) == (maximum is not None)
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


def test_reordered_read_receipt_fails_case_replay(tmp_path):
    _, identity = start_case(tmp_path)
    fixture = DocumentaryFixture(lambda p: accept() if p.payload['feedback'] else retained('three_inspections'))
    result = continue_case(tmp_path, identity, fixture)
    assert verify_case(tmp_path, identity) == result
    path = tmp_path / 'v5-cases' / identity / 'attempts' / 'r0-reflect-1.decision.json'
    record = read_record(path)
    record['feedback']['results'].reverse()
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='receipt inventory or integrity'):
        verify_case(tmp_path, identity)


def test_execution_limit_is_committed_and_requires_native_tools(tmp_path):
    first, _ = start_case(tmp_path / 'first', maximum=1)
    second, _ = start_case(tmp_path / 'second', maximum=2)
    assert first.digest != second.digest
    with pytest.raises(ValueError, match='Reflection execution requires native construction tools'):
        start_case(tmp_path / 'non-native', native=False)
    with pytest.raises(ValueError, match='less than or equal to 3'):
        start_case(tmp_path / 'excessive', maximum=4)


def test_incomplete_response_executes_no_reads_and_uses_existing_turn_limit(tmp_path, monkeypatch):
    _, identity = start_case(tmp_path, turns=2)
    forbid_reads(monkeypatch)
    incomplete = retained('three_inspections').model_copy(update={'finish_reason': 'length'})

    def reflect(packet):
        feedback = packet.payload['feedback']
        if not feedback:
            return incomplete
        assert feedback['errors'][0]['code'] == 'incomplete_response'
        return accept()

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert result.disposition == 'admitted'
    assert verify_case(tmp_path, identity) == result


def test_fresh_correction_still_requires_shared_attempt_capacity(tmp_path):
    from private_client_graph.research.live_accounting import authorize_external_invocation, reserve_external_attempt

    task = initialize_task(tmp_path, 'Fixture for an intervening shared reservation')
    shared_cap = 17
    _, identity = start_case(tmp_path, authority=lambda p: LiveAuthority(
        plan_digest=p.digest, task_cap=shared_cap, approval_reference='Provider-free fixture', staged_completion=True))
    other = authorize_external_invocation(tmp_path, purpose='Substituted same-task fixture', task_cap=shared_cap,
                                        invocation_cap=12, approval_reference='Provider-free fixture')

    def reflect(packet):
        assert not packet.payload['feedback']
        for index in range(12):
            assert reserve_external_attempt(tmp_path, authorization=other['authorization'], attempt_id=f'fixture-{index}')
        return retained('five_terms')

    fixture = DocumentaryFixture(reflect)
    result = continue_case(tmp_path, identity, RecordedOpenRouter(fixture))
    assert result.disposition == 'limits_reached' and 'Shared task cap reached' in result.reason
    assert result.attempts == len(fixture.packets) == 5
    assert task_state(Path(task['ledger']))['used'] == shared_cap
    assert verify_case(tmp_path, identity) == result


def test_singleton_pre_freeze_repair_keeps_existing_author_and_review_scope(tmp_path):
    _, identity = start_case(tmp_path)
    fixed = 'The dated deed was filed and the docket was complete.'

    def reflect(packet):
        if not packet.payload['feedback']:
            return calls(function('repair_draft', rationale='Clarify the filing statement.', findings=[
                {'source_id': 'S3', 'reason': 'Give the filing entry its documentary purpose.'},
            ], briefs=[]))
        assert packet.payload['feedback'] == {'status': 'authorized', 'targets': ['S3']}
        assert packet.payload['sources'][2]['text'] == fixed
        return accept()

    fixture = DocumentaryFixture(reflect)

    def provider(packet):
        if packet.stage == 'author' and 'documentary_defect' in packet.payload:
            assert packet.payload['participant'] == 'S3'
            assert packet.payload['prior_version']['text'] == _DRAFT['S3']
            fixture.packets.append(packet)
            return ProviderResponse(output={'title': 'S3', 'text': fixed})
        if packet.stage == 'review':
            assert set(packet.payload) == {'cutoff', 'sources', 'ontology'}
            assert packet.payload['sources'][2]['text'] == fixed
        return fixture(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted' and result.admission.revision == 0
    assert sum(packet.stage == 'author' for packet in fixture.packets) == 4
    assert sum(packet.stage == 'review' for packet in fixture.packets) == 5
    assert verify_case(tmp_path, identity) == result

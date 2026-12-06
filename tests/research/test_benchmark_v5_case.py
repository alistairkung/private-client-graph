from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.case import (
    continue_case, preflight_case, submit_case, verify_case,
)
from private_client_graph.research.benchmark_v5.contracts import CaseRequest
from private_client_graph.research.benchmark_v5.providers import ProviderResponse


def request(brief="PRIVATE COMMISSION", **fields):
    return CaseRequest.model_validate({"documentary_brief": brief, **fields})


class DocumentaryProvider:
    def __call__(self, packet):
        if packet.stage != "design":
            assert "PRIVATE COMMISSION" not in str(packet.payload)
        if packet.stage == "design":
            output = {"cutoff": "2025-03-01", "setting": "family trust review", "contribution": "dated appointment",
                      "documentary_independence": "Uses a signed deed and no correspondence chain.",
                      "coverage_reflection": "A dated appointment is assessable from ordinary trust records.",
                      "sources": [{"id": "deed", "participant": "Trustees", "date": "2025-01-01",
                                   "purpose": "record appointment", "known_facts": ["appointment"]}]}
        elif packet.stage == "author":
            output = {"title": "Appointment", "text": "Marta Bell is trustee of Alder Trust."}
        else:
            citation = {"source_id": "deed", "quote": "Marta Bell is trustee of Alder Trust."}
            proposition = {"source": "Marta Bell", "predicate": "trustee_of", "target": "Alder Trust"}
            if packet.stage == "review":
                output = {"relationships": [{**proposition, "position": "support", "confidence": "high",
                          "timing": "current", "reason": "appointment", "routes": [{"complete": True,
                                                                                 "members": [citation]}]}],
                          "unresolved": [], "contradictions": []}
            else:
                output = {"rulings": [{**proposition, "decision": "supported", "reason": "operative deed",
                         "support": [citation], "alternatives": [{"members": [citation],
                         "contributions": ["operative appointment"]}], "single_source_check": "found"}],
                         "inspected_sources": ["deed"], "limitations": []}
        return ProviderResponse(output=output)


def test_standalone_case_admits_even_when_caller_criterion_is_unmet(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(criteria=[{"unit": "multi_source_targets", "minimum": 1}]))
    identity = submit_case(tmp_path, plan, request_key="commission-a")
    result = continue_case(tmp_path, identity, DocumentaryProvider())

    assert result.disposition == "admitted"
    assert result.criteria[0].actual == 0
    assert result.criteria[0].met is False
    assert len(result.admission.reference.proofs) == 1
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize('mode, objective', [
    ('exploratory', 'relationship_coverage'),
    ('hypothesis_driven', 'relationship_coverage'),
    ('briefed', 'negative_control'),
])
def test_designer_plans_for_ontology_and_criteria_without_leaking_intent(tmp_path, mode, objective):
    tmp_path.chmod(0o700)
    hypothesis = ({'question': 'COMMISSION QUESTION', 'capability': 'COMMISSION CAPABILITY'}
                  if mode == 'hypothesis_driven' else None)
    brief = 'PRIVATE COMMISSION' if mode == 'briefed' else None
    criteria = [{'unit': 'relationships', 'predicate': 'beneficiary_of', 'minimum': 0, 'maximum': 0}
                if objective == 'negative_control' else
                {'unit': 'formal_targets', 'predicate': 'trustee_of', 'minimum': 1, 'maximum': 2}]
    private_reflection = 'PLANNING ONLY: trusteeship is assessable at the cutoff, subject to the actual record.'
    calls = []

    def provider(packet):
        calls.append(packet.stage)
        response = DocumentaryProvider()(packet)
        if packet.stage == 'design':
            payload = packet.payload
            assert payload['generation_mode'] == mode
            assert payload['objective'] == objective
            assert 'private-client' in payload['documentary_domain']
            assert 'trust' in payload['documentary_domain']
            assert payload['criteria'] == criteria
            assert payload['documentary_brief'] == brief
            assert payload['preferences'] == ('PRIVATE PREFERENCE',)
            assert (payload['hypothesis'] or {}).get('question') == (hypothesis or {}).get('question')
            assert set(payload['ontology']) == {
                'parent_of', 'sibling_of', 'spouse_of', 'settlor_of', 'trustee_of', 'beneficiary_of',
            }
            assert payload['ontology']['parent_of']['definition'] == 'From parent to child.'
            assert payload['ontology']['trustee_of']['target_type'] == 'trust'
            assert payload['ontology']['spouse_of']['symmetric']
            assert 'coverage_reflection' in packet.output_schema['required']
            assert 'Revise the proposed history' in packet.prompt
            return response.model_copy(update={'output': {**response.output, 'coverage_reflection': private_reflection}})
        if packet.stage == 'author':
            assert set(packet.payload) == {'participant', 'date', 'purpose', 'known_facts', 'received'}
        if packet.stage == 'review':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology'}
            assert 'trustee_of' in packet.payload['ontology']
        if packet.stage == 'adjudicate':
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology', 'propositions'}
        assert not any(marker in str(packet.payload) for marker in (
            'PRIVATE PREFERENCE', 'COMMISSION QUESTION', 'COMMISSION CAPABILITY', private_reflection,
        ))
        return response

    fields = {'hypothesis': hypothesis, 'criteria': criteria, 'preferences': ['PRIVATE PREFERENCE']}
    if objective == 'negative_control':
        fields['objective'] = objective
    identity = submit_case(tmp_path, preflight_case(request(brief, **fields)), request_key='design-fit')
    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.criteria[0].met
    assert len(result.admission.reference.proofs) == 1
    assert calls[0] == 'design' and calls.count('design') == 1
    assert verify_case(tmp_path, identity) == result


def test_source_authoring_waits_for_a_designer_coverage_reflection(tmp_path):
    tmp_path.chmod(0o700)
    identity = submit_case(tmp_path, preflight_case(request()), request_key='missing-coverage-reflection')

    def provider(packet):
        assert packet.stage == 'design'
        output = DocumentaryProvider()(packet).output
        return ProviderResponse(output={key: value for key, value in output.items() if key != 'coverage_reflection'})

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert 'coverage_reflection' in result.reason
    assert result.attempts == 1
    assert verify_case(tmp_path, identity) == result


def test_designer_recovers_with_current_submission_diagnostics(tmp_path):
    """Recreate the dependency, wrapper and identifier failures from the first objective pilot."""
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'repairs': 0, 'tool_execution': {'stages': ['design']}}))
    identity = submit_case(tmp_path, plan, request_key='design-feedback')
    baseline = DocumentaryProvider()
    initial = baseline(SimpleNamespace(stage='design')).output
    brief = initial['sources'][0]
    initial['sources'] = [
        {**brief, 'received': ['appointment']},
        {**brief, 'id': 'appointment', 'date': '2025-02-01', 'received': ['letter']},
        {**brief, 'id': 'letter', 'date': '2025-02-10', 'received': ['query']},
        {**brief, 'id': 'query', 'date': '2025-02-12'},
    ]
    repaired = deepcopy(initial)
    for previous, current in zip(repaired['sources'], repaired['sources'][1:]):
        current['received'] = [previous['id']]
    repaired['sources'][0]['received'] = []
    wrapped = {'draft': repaired}
    non_string = deepcopy(initial)
    non_string['sources'][0]['received'] = [{'source_id': 'appointment'}]
    turns = []
    rejections = [wrapped, initial, non_string]

    def restore(payload):
        return ProviderResponse(output={'reflection': 'Address the latest validation errors.', 'action': {
            'tool': 'restore_structure', 'artifact_json': json.dumps(payload),
        }})

    def provider(packet):
        if packet.stage != 'design':
            assert 'latest_rejected_submission' not in packet.payload
            return baseline(packet)
        if 'task' not in packet.payload:
            return ProviderResponse(output=initial)
        task = packet.payload['task']
        turns.append(task)
        assert task['draft'] == initial
        if len(turns) == 1:
            assert task.get('latest_rejected_submission') is None
            errors = task['draft_diagnostic']['errors']
            assert [item['path'] for item in errors] == [['sources', index, 'received', 0] for index in range(3)]
            assert '2025-02-01' in errors[0]['message'] and '2025-01-01' in errors[0]['message']
            return restore(wrapped)
        latest = task['latest_rejected_submission']
        assert json.loads(latest['artifact_json']) == rejections[len(turns) - 2]
        errors = latest['diagnostic']['errors']
        if len(turns) == 2:
            assert any(item['path'] == ['draft'] and item['code'] == 'extra_forbidden' for item in errors)
            assert all('dependency' not in item['code'] for item in errors)
            return restore(initial)
        if len(turns) == 3:
            assert [item['code'] for item in errors] == ['source_dependency_later_date'] * 3
            return restore(non_string)
        assert errors == [{'path': ['sources', 0, 'received', 0], 'code': 'string_type',
                           'message': 'Input should be a valid string'}]
        return restore(repaired)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert len(turns) == 4
    assert len(result.admission.reference.sources) == 4
    assert verify_case(tmp_path, identity) == result


def test_designer_stage_budget_can_use_its_twentieth_correction(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(qualification={'max_sources': 1},
                                  limits={'repairs': 0, 'attempts': 35, 'max_usd': 8, 'tool_execution': {
        'stages': ['design', 'review'], 'model_turns': 1, 'tool_actions': 1,
        'stage_limits': {'design': {'model_turns': 20, 'tool_actions': 20,
                                    'input_tokens': 655360, 'output_tokens': 81920, 'seconds': 2400}},
    }}))
    identity = submit_case(tmp_path, plan, request_key='design-20-turns')
    baseline = DocumentaryProvider()
    design_turns = []
    review_turns = []

    def provider(packet):
        if packet.stage == 'design':
            if 'task' not in packet.payload:
                return ProviderResponse(output={'setting': 'A draft with missing fields'})
            design_turns.append(packet.payload['task']['turns_remaining'])
            if design_turns[-1] > 1:
                return ProviderResponse(output={'reflection': 'Inspect the draft.', 'action': {'tool': 'inspect'}})
            return ProviderResponse(output={'reflection': 'Replace the incomplete draft.', 'action': {
                'tool': 'restore_structure', 'artifact_json': json.dumps(baseline(packet).output),
            }})
        if packet.stage == 'review' and not review_turns:
            if 'task' not in packet.payload:
                return ProviderResponse(output={})
            review_turns.append(packet.payload['task']['turns_remaining'])
            return ProviderResponse(output={'reflection': 'Restore the missing fields.', 'action': {
                'tool': 'restore_structure', 'artifact_json': json.dumps(baseline(packet).output),
            }})
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert design_turns == list(range(20, 0, -1))
    assert review_turns == [1]
    assert result.attempts == 29
    assert verify_case(tmp_path, identity) == result


def test_submission_is_idempotent_and_distinct_cases_can_overlap(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request())
    first = submit_case(tmp_path, plan, request_key="one")
    assert submit_case(tmp_path, plan, request_key="one") == first
    with pytest.raises(ValueError, match="request key"):
        submit_case(tmp_path, preflight_case(request("different")), request_key="one")
    second = submit_case(tmp_path, plan, request_key="two")
    with ThreadPoolExecutor(2) as service:
        results = list(service.map(lambda key: continue_case(tmp_path, key, DocumentaryProvider()), (first, second)))
    assert results[0].case_id != results[1].case_id
    assert sorted(result.disposition for result in results) == ["admitted", "rejected"]


def test_cancelled_case_replays_without_dispatching(tmp_path):
    from private_client_graph.research.benchmark_v5.case import cancel_case
    tmp_path.chmod(0o700)
    identity = submit_case(tmp_path, preflight_case(request()), request_key='cancel')
    cancel_case(tmp_path, identity)
    result = continue_case(tmp_path, identity, lambda _: pytest.fail('Cancelled cases cannot dispatch'))
    assert result.disposition == 'cancelled'
    assert result.attempts == 0
    assert verify_case(tmp_path, identity) == result


def test_incomplete_panel_is_an_operational_failure(tmp_path):
    tmp_path.chmod(0o700)

    def provider(packet):
        if packet.stage == 'review' and packet.route.temperature == 0.5:
            raise TimeoutError
        return DocumentaryProvider()(packet)

    from private_client_graph.research.benchmark_v5.contracts import ModelRoute, Qualification, ReviewerSeat
    profile = Qualification(seats=(ReviewerSeat(id='blocked', route=ModelRoute(temperature=0.5)),
                                   *(ReviewerSeat(id=f'valid{i}') for i in range(4))))
    identity = submit_case(tmp_path, preflight_case(request(qualification=profile)), request_key='incomplete')
    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert result.admission is None
    assert result.reason == 'TimeoutError'
    assert result.panels[0].seats['blocked'] == 'failed'
    assert result.panels[0].votes[0].counts == {'support': 4, 'reject': 0, 'uncertain': 0, 'omitted': 0}
    assert verify_case(tmp_path, identity) == result


def test_authorized_case_spends_shared_ledger_slots_only_once(tmp_path):
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task, task_state
    from pathlib import Path

    class FakeOpenRouter(OpenRouter):
        def __init__(self):
            self.calls = 0

        def __call__(self, packet):
            self.calls += 1
            return DocumentaryProvider()(packet)

    tmp_path.chmod(0o700)
    task = initialize_task(tmp_path, 'no-network ledger fixture')
    plan = preflight_case(request())
    provider = FakeOpenRouter()
    unauthorized = submit_case(tmp_path, plan, request_key='recorded-only')
    with pytest.raises(ValueError, match='Authorized live'):
        continue_case(tmp_path, unauthorized, provider)
    assert provider.calls == 0
    identity = submit_case(tmp_path, plan, request_key='authorized',
                           authority=LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference='fixture'))
    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert provider.calls == task_state(Path(task['ledger']))['used'] == result.attempts == 8
    assert continue_case(tmp_path, identity, provider) == result
    assert verify_case(tmp_path, identity) == result
    assert provider.calls == 8


def test_preflight_resolves_trusted_price_and_validates_route_family():
    plan = preflight_case(request(qualification={'designer': {'input_usd_per_million': 0,
                                                              'output_usd_per_million': 0}}))
    designer = plan.request.qualification.designer
    assert designer.input_usd_per_million > 0 and designer.output_usd_per_million > 0
    with pytest.raises(ValueError, match='approved OpenRouter route'):
        preflight_case(request(qualification={'designer': {'family': 'anthropic'}}))


@pytest.mark.parametrize(('model', 'provider'), [
    ('different-model', 'DeepInfra'), ('deepseek/deepseek-v4-flash', 'another-provider'),
    ('deepseek/deepseek-v4-flash', None), ('deepseek/deepseek-v4-flash', 'DeepInfra'),
])
def test_openrouter_rejects_uncommitted_serving_route(monkeypatch, model, provider):
    import httpx2

    from private_client_graph.research.benchmark_v5.contracts import ModelRoute
    from private_client_graph.research.benchmark_v5.providers import OpenRouter, Packet, RouteObservationError

    def post(url, *, json, **kwargs):
        assert json['provider']['only'] == ['deepinfra']
        assert json['provider']['allow_fallbacks'] is False
        assert json['provider']['max_price'] == {'prompt': 1.5, 'completion': 7.5, 'request': 0}
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'model': model, 'provider': provider, 'id': 'fixture',
            'choices': [{'message': {'content': '{}'}}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'cost': 1 if provider == 'DeepInfra' and model != 'different-model' else 0.000001},
        })

    monkeypatch.setattr(httpx2, 'post', post)
    packet = Packet(stage='review', prompt='Fixture', payload={}, output_schema={}, route=ModelRoute())
    with pytest.raises(RouteObservationError, match='committed') as error:
        OpenRouter('unused-key')(packet)
    assert error.value.response.provider == provider
    assert error.value.response.usd is not None


@pytest.mark.parametrize('omit_last', [False, True])
def test_each_minority_proposition_and_objection_has_retained_disposition(tmp_path, omit_last):
    import threading

    class DisputedMatter(DocumentaryProvider):
        def __init__(self):
            self.lock = threading.Lock()
            self.readers = 0

        def __call__(self, packet):
            if packet.stage == 'triage':
                issues = packet.payload['issues']
                assert {row['kind'] for row in issues} == {
                    'minority_proposition', 'majority_objection', 'documentary_contradiction', 'open_question',
                }
                assert len({row['id'] for row in issues}) == 4
                assert 'r1' not in packet.payload and 'votes' not in packet.payload
                if omit_last:
                    issues = issues[:-1]
                return ProviderResponse(output={'reason': 'Independent dispute assessment', 'dispositions': [
                    {'issue_id': row['id'], 'decision': 'unresolved' if row['kind'] == 'minority_proposition'
                     else 'immaterial', 'reason': 'Assessed against operative terms'} for row in issues
                ]})

            response = super().__call__(packet)
            if packet.stage != 'review':
                return response
            with self.lock:
                self.readers += 1
                dissent = self.readers == 1
            if not dissent:
                return response
            first, = response.output['relationships']
            return ProviderResponse(output={
                'relationships': [{**first, 'position': 'reject', 'reason': 'Appointment may have expired'},
                                  {**first, 'target': 'Another Trust', 'reason': 'Second appointment'}],
                'contradictions': ['An inconsistent trust name was used.'],
                'unresolved': ['The effective date may differ.'],
            })

    tmp_path.chmod(0o700)
    identity = submit_case(tmp_path, preflight_case(request()), request_key='disputed')
    result = continue_case(tmp_path, identity, DisputedMatter())
    if omit_last:
        assert result.disposition == 'failed'
        assert 'one disposition per' in result.reason
    else:
        assert result.disposition == 'diagnostic_only'
        triage, = result.disputes
        assert len(triage.issues) == len(triage.assessment.dispositions) == 4
    assert verify_case(tmp_path, identity) == result


def test_adjudication_reuses_hash_bound_source_search(tmp_path):
    from private_client_graph.research.benchmark_v5.storage import read_record

    class SearchProvider(DocumentaryProvider):
        def __call__(self, packet):
            if packet.stage == 'search_plan':
                return ProviderResponse(output={'terms': ['Marta Bell', 'not found']})
            return super().__call__(packet)

    tmp_path.chmod(0o700)
    plan = preflight_case(request(qualification={'search_followup': True}))
    identity = submit_case(tmp_path, plan, request_key='shared-search')
    result = continue_case(tmp_path, identity, SearchProvider())
    assert result.disposition == 'admitted'
    packet = read_record(tmp_path / 'v5-cases' / identity / 'attempts' / 'r0-adjudicate.start.json')['request']
    search = packet['payload']['search']
    assert search['source_ids'] == ['deed']
    assert set(search['source_hashes']) == {'deed'}
    assert search['passages'][0]['text'] == result.admission.reference.sources[0].text
    assert search['coverage'][0]['covered_hits'] == 1
    assert verify_case(tmp_path, identity) == result


def test_machine_worker_dispatch_overlaps_distinct_cases(tmp_path):
    from threading import Barrier, Event

    from private_client_graph.research.benchmark_v5.case import case_status, dispatch_case

    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task, task_state

    tmp_path.chmod(0o700)
    task = initialize_task(tmp_path, 'concurrent recorded provider fixture')

    started = Barrier(3)
    finish = Event()

    class IndependentMatter(DocumentaryProvider, OpenRouter):
        def __init__(self, name):
            self.name = name

        def __call__(self, packet):
            if packet.stage == 'design':
                started.wait(timeout=10)
                assert finish.wait(timeout=10)
            base = super().__call__(packet)
            # Use a second exact documentary history and keep its reference consistent.
            return ProviderResponse.model_validate_json(base.model_dump_json().replace('Marta Bell', self.name))

    plan = preflight_case(request())
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=40, approval_reference='fixture')
    identifiers = [submit_case(tmp_path, plan, request_key=key, authority=authority) for key in ('first', 'second')]
    assert [case_status(tmp_path, case)['state'] for case in identifiers] == ['pending', 'pending']
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [dispatch_case(tmp_path, case, IndependentMatter(name), executor=workers)
                   for case, name in zip(identifiers, ('Marta Bell', 'Sasha Knox'), strict=True)]
        try:
            started.wait(timeout=10)
            assert [case_status(tmp_path, case)['state'] for case in identifiers] == ['running', 'running']
            assert all(not future.done() for future in futures)
        finally:
            finish.set()
        outcomes = [future.result(timeout=10) for future in futures]
    assert [row.disposition for row in outcomes] == ['admitted', 'admitted']
    assert all(row.admission.documentary_independence for row in outcomes)
    assert task_state(Path(task['ledger']))['used'] == sum(row.attempts for row in outcomes)
    assert [verify_case(tmp_path, case) for case in identifiers] == outcomes


def test_uncommitted_openrouter_observation_retains_usage_and_fails_closed(tmp_path, monkeypatch):
    import httpx2

    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority, read_record
    from private_client_graph.research.live_accounting import initialize_task

    def post(url, **kwargs):
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'model': 'deepseek/deepseek-v4-flash', 'provider': 'unapproved', 'id': 'fixture',
            'choices': [{'message': {'content': '{}'}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 1, 'cost': 0.000001},
        })

    monkeypatch.setattr(httpx2, 'post', post)
    tmp_path.chmod(0o700)
    initialize_task(tmp_path, 'recorded provider route fixture')
    plan = preflight_case(request())
    identity = submit_case(tmp_path, plan, request_key='route-failure',
                           authority=LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference='fixture'))
    result = continue_case(tmp_path, identity, OpenRouter('mock-only'))
    assert result.disposition == 'failed'
    assert 'serving provider differs' in result.reason
    record = read_record(tmp_path / 'v5-cases' / identity / 'attempts' / 'design.result.json')
    assert record['response']['provider'] == 'unapproved'
    assert result.attempts == 1 and result.reported_usd is not None
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize(('stage', 'kind'), [
    ('author', 'schema_echo'),
    ('author', 'wrapped_document'),
    ('review', 'truncated'),
    ('review', 'markdown_and_prose'),
    ('review', 'identical_duplicate'),
    ('review', 'conflicting_positions'),
    ('review', 'source_id_endpoint'),
    ('review', 'connect_error'),
    ('review', 'read_timeout'),
])
def test_output_failure_retries_are_bounded_and_replayable(tmp_path, stage, kind):
    import httpx2

    def provider(packet):
        response = DocumentaryProvider()(packet)
        if packet.stage != stage or any(attempts.iterdir()):
            return response
        (attempts / 'first-call').touch(exist_ok=True)
        if kind == 'schema_echo':
            return ProviderResponse(output={'type': 'object', 'properties': {}, 'required': ['title', 'text']})
        if kind == 'wrapped_document':
            return ProviderResponse(output={'type': 'json_object', 'json_object': response.output})
        if kind == 'truncated':
            return ProviderResponse(output={}, raw_content='{"relationships":[{"source_id',
                                    finish_reason='length', native_finish_reason='max_output_tokens',
                                    reasoning_tokens=3584)
        if kind == 'markdown_and_prose':
            raw = '```json\n{"relationships":[],"unresolved":[],"contradictions":[]}\nReader notes'
            return ProviderResponse(output={}, raw_content=raw, finish_reason='stop')
        if kind == 'connect_error':
            raise httpx2.ConnectError('provider connection could not be established')
        if kind == 'read_timeout':
            raise httpx2.ReadTimeout('dispatch outcome unknown')
        opinion = response.output['relationships'][0]
        if kind == 'source_id_endpoint':
            return ProviderResponse(output={**response.output, 'relationships': [{**opinion, 'source': 'deed'}]})
        repeated = opinion if kind == 'identical_duplicate' else {**opinion, 'position': 'uncertain'}
        return ProviderResponse(output={**response.output, 'relationships': [opinion, repeated]})

    import threading

    lock = threading.Lock()

    def fixture(packet):
        with lock:
            return provider(packet)

    attempts = tmp_path / 'fixture'
    attempts.mkdir()
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'output_retries': 1}))
    identity = submit_case(tmp_path, plan, request_key=kind)
    result = continue_case(tmp_path, identity, fixture)
    terminal = kind in {'conflicting_positions', 'source_id_endpoint', 'read_timeout'}
    assert result.disposition == ('failed' if terminal else 'admitted')
    retries = [name for name in result.receipt_digests if name.startswith('retry-') and name.endswith('.start.json')]
    assert len(retries) == (0 if terminal or kind == 'identical_duplicate' else 1)
    if kind == 'truncated':
        assert all(status == 'valid' for status in result.panels[0].seats.values())
    assert verify_case(tmp_path, identity) == result


def test_native_openrouter_schema_and_completion_metadata(monkeypatch):
    import json

    import httpx2
    from benchmark_v3.exploratory_consensus import Review

    from private_client_graph.research.benchmark_v5.contracts import DocumentaryText
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.workflow import stage_packet

    plan = preflight_case(CaseRequest())
    route = plan.request.qualification.author
    assert route.output_limit == 2048
    reviewer = plan.request.qualification.seats[0].route
    assert reviewer.output_limit == 8192

    def post(url, *, json: dict, **kwargs):
        calls.append(json)
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'model': route.model, 'provider': 'DeepInfra', 'id': 'fixture',
            'choices': [{'finish_reason': 'length', 'native_finish_reason': 'max_output_tokens',
                         'message': {'content': '{"part'}}],
            'usage': {'prompt_tokens': 111, 'completion_tokens': 2048, 'cost': 0.001,
                      'completion_tokens_details': {'reasoning_tokens': 1900}},
        })

    calls = []
    monkeypatch.setattr(httpx2, 'post', post)
    author_packet = stage_packet('author', {'purpose': 'fictional example'}, route, DocumentaryText)
    result = OpenRouter('unused-key')(author_packet)
    sent = calls[0]
    assert sent['response_format'] == {'type': 'json_schema', 'json_schema': {
        'name': 'pcg_case_author', 'strict': True, 'schema': author_packet.output_schema}}
    assert sent['provider']['require_parameters'] is True
    assert sent['plugins'] == [{'id': 'response-healing', 'enabled': False}, {'id': 'web', 'enabled': False}]
    assert sent['max_tokens'] == 2048
    assert json.loads(sent['messages'][1]['content']) == {'documentary_input': author_packet.payload}
    assert set(author_packet.output_schema['properties']) == {'title', 'text'}
    assert author_packet.output_schema['additionalProperties'] is False
    assert result.finish_reason == 'length'
    assert result.native_finish_reason == 'max_output_tokens'
    assert result.reasoning_tokens == 1900
    assert result.raw_content == '{"part'

    review_packet = stage_packet('review', {}, reviewer, Review)
    assert review_packet.output_schema['$defs']['Opinion']['additionalProperties'] is False
    assert set(review_packet.output_schema['$defs']['Citation']['required']) == {'source_id', 'quote'}


def test_discovered_profiles_display_preflight_stage_limits(capsys):
    import json

    from private_client_graph.research.benchmark_v5.__main__ import main

    main(['discover'])
    for profile in json.loads(capsys.readouterr().out)['qualification'].values():
        committed = preflight_case(CaseRequest.model_validate({'qualification': profile})).request.qualification
        assert committed.author.output_limit == 2048
        assert {seat.route.output_limit for seat in committed.seats} == {8192}


@pytest.mark.parametrize('retries', [0, 1])
def test_schema_failure_stops_after_authorized_attempts(tmp_path, retries):
    def malformed_author(packet):
        if packet.stage == 'author':
            return ProviderResponse(output={'json_object': {'title': 'Draft', 'text': 'Text'}})
        return DocumentaryProvider()(packet)

    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'output_retries': retries}))
    identity = submit_case(tmp_path, plan, request_key='invalid-both-times')
    result = continue_case(tmp_path, identity, malformed_author)
    assert result.disposition == 'failed'
    assert result.attempts == 2 + retries
    assert verify_case(tmp_path, identity) == result


def test_author_recovers_with_isolated_reflection_and_replays(tmp_path):
    tmp_path.chmod(0o700)
    request_plan = preflight_case(request(limits={'remediation': {'stages': ['author']}}))
    identity = submit_case(tmp_path, request_plan, request_key='author-reflection')
    baseline = DocumentaryProvider()
    corrective_calls = []

    def provider(packet):
        if packet.stage != 'author':
            return baseline(packet)
        if 'remediation' not in packet.payload:
            return ProviderResponse(output={'title': 'Appointment'})
        corrective_calls.append(packet)
        context = packet.payload['remediation']
        assert context['diagnostic']['kind'] == 'structural'
        assert context['previous_output'] == {'title': 'Appointment'}
        assert 'PRIVATE COMMISSION' not in str(packet.payload)
        return ProviderResponse(output={
            'reflection': 'The document body was absent. Use the original participant-local facts.',
            'action': 'resubmit_artifact',
            'artifact': {'title': 'Appointment', 'text': 'Marta Bell is trustee of Alder Trust.'},
        })

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert len(corrective_calls) == 1
    assert any(name.endswith('.remediation.json') for name in result.receipt_digests)
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize(('failure', 'expected_action'), [
    ('duplicate', None),
    ('endpoint', 'reconsider_own_review'),
    ('conflict', 'reconsider_own_review'),
    ('truncated', 'resubmit_artifact'),
])
def test_review_remediation_is_slot_local_and_keeps_one_vote(tmp_path, failure, expected_action):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['review'], 'reviewer_reconsideration': True}}))
    identity = submit_case(tmp_path, plan, request_key=failure)
    baseline = DocumentaryProvider()
    calls = []
    corrections = []

    def provider(packet):
        response = baseline(packet)
        if packet.stage != 'review':
            return response
        if 'remediation' in packet.payload:
            corrections.append(packet)
            first = calls[0]
            assert packet.route == first.route
            assert packet.payload['original_input'] == first.payload
            assert set(first.payload) == {'sources', 'cutoff', 'ontology'}
            assert packet.payload['remediation']['authorized_action'] == expected_action
            return ProviderResponse(output={
                'action': expected_action, 'reflection': 'The deed names the individual and establishes the relationship.',
                'artifact': response.output,
            })
        calls.append(packet)
        if len(calls) != 1:
            return response
        opinion = response.output['relationships'][0]
        if failure == 'truncated':
            return ProviderResponse(output={}, raw_content='{"relationships":[', finish_reason='length')
        rows = {
            'duplicate': [opinion, {**opinion, 'reason': 'A second observation on the same proposition.'}],
            'endpoint': [{**opinion, 'source': 'deed'}],
            'conflict': [opinion, {**opinion, 'position': 'uncertain'}],
        }
        return ProviderResponse(output={**response.output, 'relationships': rows[failure]})

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert len(calls) == 5 and len(corrections) == (expected_action is not None)
    assert result.panels[0].votes[0].counts == {'support': 5, 'reject': 0, 'uncertain': 0, 'omitted': 0}
    assert verify_case(tmp_path, identity) == result


def test_conflicting_review_requires_explicit_reconsideration_authority(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['review']}}))
    identity = submit_case(tmp_path, plan, request_key='no-authority')
    baseline = DocumentaryProvider()

    def provider(packet):
        assert 'remediation' not in packet.payload
        response = baseline(packet)
        if packet.stage == 'review':
            opinion = response.output['relationships'][0]
            return ProviderResponse(output={**response.output,
                                            'relationships': [opinion, {**opinion, 'position': 'uncertain'}]})
        return response

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'diagnostic_only'
    assert result.attempts == 7
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize('change_ruling', [False, True])
def test_evidence_correction_can_repair_quote_but_cannot_change_ruling(tmp_path, change_ruling):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['adjudicate']}}))
    identity = submit_case(tmp_path, plan, request_key='quote-guard')
    baseline = DocumentaryProvider()

    def provider(packet):
        response = baseline(packet)
        if packet.stage != 'adjudicate':
            return response
        ruling = response.output['rulings'][0]
        if 'remediation' not in packet.payload:
            ruling['support'][0] = {'source_id': 'deed', 'quote': 'A misquoted appointment'}
            return response
        assert packet.payload['remediation']['diagnostic']['kind'] == 'quotation'
        if change_ruling:
            ruling['decision'] = 'unresolved'
        return ProviderResponse(output={'action': 'correct_quotations', 'reflection': 'Quote the body exactly.',
                                        'artifact': response.output})

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == ('failed' if change_ruling else 'admitted')
    if change_ruling:
        assert 'outside the authorized citations' in result.reason
    else:
        assert len(result.admission.reference.proofs) == 1
    assert verify_case(tmp_path, identity) == result


def test_exact_author_wrapper_is_removed_without_a_provider_correction(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['author']}}))
    identity = submit_case(tmp_path, plan, request_key='exact-wrapper')
    baseline = DocumentaryProvider()

    def provider(packet):
        assert 'remediation' not in packet.payload
        response = baseline(packet)
        if packet.stage == 'author':
            return ProviderResponse(output={'type': 'json_object', 'json_object': response.output})
        return response

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.attempts == 8
    assert verify_case(tmp_path, identity) == result


def test_uncertain_corrective_attempt_is_never_reissued(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['author']}}))
    identity = submit_case(tmp_path, plan, request_key='interrupted-correction')
    baseline = DocumentaryProvider()

    class DeliveryInterrupted(BaseException):
        pass

    def provider(packet):
        if 'remediation' in packet.payload:
            raise DeliveryInterrupted()
        if packet.stage == 'author':
            return ProviderResponse(output={'title': 'Appointment'})
        return baseline(packet)

    with pytest.raises(DeliveryInterrupted):
        continue_case(tmp_path, identity, provider)
    result = continue_case(tmp_path, identity, lambda _: pytest.fail('Reserved attempts cannot be issued again'))
    assert result.disposition == 'failed'
    assert 'uncertain' in result.reason
    assert result.attempts == 3
    assert verify_case(tmp_path, identity) == result


def test_prohibited_review_action_stops_before_dispatching_other_seats(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['review']}}))
    identity = submit_case(tmp_path, plan, request_key='prohibited-action')
    baseline = DocumentaryProvider()

    def provider(packet):
        if packet.stage != 'review':
            return baseline(packet)
        if 'remediation' not in packet.payload:
            return ProviderResponse(output={}, output_error='invalid_json', raw_content='truncated fragment ')
        return ProviderResponse(output={'action': 'weaken_threshold', 'reflection': 'It would make admission easier.',
                                        'artifact': baseline(packet).output})

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert result.attempts == 4
    assert result.reason == 'Proposed remediation action was not authorized'
    assert list(result.panels[0].seats.values()).count('not_dispatched') == 4
    assert verify_case(tmp_path, identity) == result


def test_valid_uncertainty_is_not_a_remediation_trigger(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'remediation': {'stages': ['review'], 'reviewer_reconsideration': True}}))
    identity = submit_case(tmp_path, plan, request_key='valid-uncertainty')
    baseline = DocumentaryProvider()
    seats = 0

    def provider(packet):
        nonlocal seats
        assert 'remediation' not in packet.payload
        if packet.stage == 'triage':
            return ProviderResponse(output={
                'dispositions': [{'issue_id': row['id'], 'decision': 'unresolved', 'reason': 'Credible as written.'}
                                 for row in packet.payload['issues']],
                'reason': 'Documentary uncertainty remains.',
            })
        response = baseline(packet)
        if packet.stage == 'review':
            seats += 1
            if seats == 1:
                response.output['relationships'][0]['position'] = 'uncertain'
        return response

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'diagnostic_only'
    assert seats == 5
    assert result.panels[0].votes[0].counts['uncertain'] == 1
    assert verify_case(tmp_path, identity) == result


def test_case_tool_roles_replay_through_admission(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'repairs': 0, 'attempts': 60, 'max_usd': 8,
                                         'tool_execution': {'stages': ['author', 'review']}}))
    identity = submit_case(tmp_path, plan, request_key='tool-author')
    baseline = DocumentaryProvider()

    def provider(packet):
        if packet.stage != 'author':
            return baseline(packet)
        if 'task' not in packet.payload:
            return ProviderResponse(output={'title': 'Appointment'})
        context = packet.payload['task']
        assert set(packet.payload) == {'original_input', 'task'}
        assert 'PRIVATE COMMISSION' not in str(packet.payload)
        if context['diagnostic'] is not None:
            return ProviderResponse(output={'reflection': 'Add the missing document body.', 'action': {
                'tool': 'restore_structure', 'artifact_json':
                '{"title":"Appointment","text":"Marta Bell is trustee of Alder Trust."}',
            }})
        pytest.fail('A valid author correction requires no additional provider turn')

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert result.attempts == 9
    assert len(result.admission.reference.proofs) == 1
    assert verify_case(tmp_path, identity) == result


def test_exhausted_reviewer_task_does_not_block_other_seats(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'repairs': 0, 'tool_execution': {
        'stages': ['review'], 'model_turns': 1,
    }}))
    identity = submit_case(tmp_path, plan, request_key='tool-local-limit')
    baseline = DocumentaryProvider()
    initial = 0

    def provider(packet):
        nonlocal initial
        if packet.stage == 'review':
            if 'task' in packet.payload:
                return ProviderResponse(output={'reflection': 'Tried an ineligible action.', 'action': {
                    'tool': 'correct_quotations', 'edits': [{'path': ['source'], 'selection': {'source_id': 'deed', 'start': 0, 'end': 5}}],
                }})
            initial += 1
            if initial == 1:
                return ProviderResponse(output={})
        assert packet.stage != 'adjudicate'
        return baseline(packet)

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert 'Individual task turn' in result.reason
    assert initial == 5
    assert list(result.panels[0].seats.values()).count('valid') == 4
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize('failure', ['provider-authority', 'route-integrity'])
def test_tool_case_hard_stops_on_actual_provider_or_route_violation(tmp_path, failure):
    import httpx2
    from private_client_graph.research.benchmark_v5.providers import RouteObservationError

    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'repairs': 0, 'tool_execution': {'stages': ['review']}}))
    identity = submit_case(tmp_path, plan, request_key=failure)
    baseline = DocumentaryProvider()
    reviews = 0

    def provider(packet):
        nonlocal reviews
        if packet.stage != 'review':
            return baseline(packet)
        reviews += 1
        if failure == 'route-integrity':
            raise RouteObservationError('Committed route mismatch', ProviderResponse(output={}))
        http_request = httpx2.Request('POST', 'https://provider.example')
        raise httpx2.HTTPStatusError('Provider authority denied', request=http_request,
                                     response=httpx2.Response(403, request=http_request))

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert reviews == 1
    assert result.attempts == 3
    assert list(result.panels[0].seats.values()).count('not_dispatched') == 4
    assert verify_case(tmp_path, identity) == result


def test_adjudication_tool_changes_only_the_diagnosed_quote(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(limits={'repairs': 0, 'tool_execution': {'stages': ['adjudicate']}}))
    identity = submit_case(tmp_path, plan, request_key='adjudication-tool')
    baseline = DocumentaryProvider()

    def provider(packet):
        if packet.stage != 'adjudicate':
            return baseline(packet)
        if 'task' not in packet.payload:
            response = baseline(packet)
            response.output['rulings'][0]['support'][0] = {'source_id': 'deed', 'quote': 'an inexact quote'}
            return response
        if packet.payload['task']['diagnostic']:
            assert packet.payload['task']['diagnostic']['paths'] == [['rulings', 0, 'support', 0]]
            return ProviderResponse(output={'reflection': 'Use the exact signed sentence.', 'action': {
                'tool': 'correct_quotations', 'edits': [{
                    'path': ['rulings', 0, 'support', 0],
                    'selection': {'source_id': 'deed', 'start': 0, 'end': len('Marta Bell is trustee of Alder Trust.')},

                }],
            }})
        pytest.fail('A valid ruling correction requires no additional provider turn')

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert len(result.admission.reference.proofs) == 1
    assert verify_case(tmp_path, identity) == result


def test_live_authority_violation_blocks_reservations_across_the_shared_task(tmp_path, monkeypatch):
    import httpx2
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task, task_state

    tmp_path.chmod(0o700)
    ledger = initialize_task(tmp_path, 'tool integrity fixture')
    plan = preflight_case(request(limits={'repairs': 0, 'tool_execution': {'stages': ['review']}}))
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=80, approval_reference='fixture')
    first = submit_case(tmp_path, plan, request_key='integrity-first', authority=authority)
    second = submit_case(tmp_path, plan, request_key='integrity-second', authority=authority)
    baseline = DocumentaryProvider()
    calls = []

    def provider(self, packet):
        calls.append(packet.stage)
        if packet.stage == 'review':
            req = httpx2.Request('POST', 'https://provider.example')
            raise httpx2.HTTPStatusError('Provider authority denied', request=req,
                                         response=httpx2.Response(403, request=req))
        return baseline(packet)

    monkeypatch.setattr(OpenRouter, '__call__', provider)
    client = OpenRouter('unused fixture credential')
    initial = continue_case(tmp_path, first, client)
    stopped = continue_case(tmp_path, second, client)
    assert calls == ['design', 'author', 'review']
    assert task_state(Path(ledger['ledger']))['used'] == 3
    assert 'Provider HTTP 403' in initial.reason
    assert 'Shared execution authority stopped' in stopped.reason and stopped.attempts == 0
    assert verify_case(tmp_path, first) == initial
    assert verify_case(tmp_path, second) == stopped


def test_native_case_without_bound_wallet_does_not_become_terminal(tmp_path, monkeypatch):
    from decimal import Decimal

    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.provider_funding import (
        FinancialCapacityExceeded, WalletPolicy, funds_for, rolling_funding,
    )

    root = tmp_path / 'study'
    root.mkdir(mode=0o700)
    initialize_task(root, 'Wallet continuation fixture')
    wallet = WalletPolicy(directory=tmp_path / 'account', openrouter_protected_usd=Decimal('1'),
                          deepseek_protected_usd=Decimal('1'))
    plan = preflight_case(request())
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference='fixture')
    identity = submit_case(root, plan, request_key='wallet-scope-fixture', authority=authority)
    monkeypatch.setattr('private_client_graph.research.provider_funding.read_provider_headroom',
                        lambda *_, **__: Decimal('100'))
    with rolling_funding(root, wallet, openrouter='fixture', deepseek=''):
        assert funds_for(root) is not None
    with pytest.raises(FinancialCapacityExceeded, match='previously bound'):
        continue_case(root, identity, lambda _: pytest.fail('The Case attempted dispatch without its wallet'))
    case = root / 'v5-cases' / identity
    assert not (case / 'result.json').exists() and not (case / 'execution-start.json').exists()
    class FixtureOpenRouter(OpenRouter):
        def __call__(self, packet):
            return DocumentaryProvider()(packet)

    with rolling_funding(root, wallet, openrouter='fixture', deepseek=''):
        result = continue_case(root, identity, FixtureOpenRouter('fixture'))
    assert result.disposition == 'admitted'
    assert verify_case(root, identity) == result


def test_case_binds_wallet_before_publishing_native_authority(tmp_path, monkeypatch):
    from decimal import Decimal
    from pathlib import Path

    from private_client_graph.research.benchmark_v5 import case as case_runtime
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task
    from private_client_graph.research.provider_funding import FinancialCapacityExceeded, WalletPolicy, rolling_funding

    root = tmp_path / 'study'
    root.mkdir(mode=0o700)
    task = initialize_task(root, 'Wallet publication fixture')
    wallet = WalletPolicy(directory=tmp_path / 'account', openrouter_protected_usd=Decimal('1'),
                          deepseek_protected_usd=Decimal('1'))
    plan = preflight_case(request())
    authority = LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference='fixture')
    native_put = case_runtime.put_record

    def interrupted(path, value):
        if path.name == 'submission.json':
            assert (Path(task['ledger']) / 'rolling-funding.json').is_file()
            raise BlockingIOError('Substituted interruption before native authority publication')
        native_put(path, value)

    with monkeypatch.context() as before_publication:
        before_publication.setattr(case_runtime, 'put_record', interrupted)
        with rolling_funding(root, wallet, openrouter='fixture', deepseek=''):
            with pytest.raises(BlockingIOError, match='before native authority'):
                submit_case(root, plan, request_key='first', authority=authority)
    assert not list(Path(task['ledger']).glob('authorizations/*.json'))
    with pytest.raises(FinancialCapacityExceeded, match='previously bound'):
        submit_case(root, plan, request_key='first', authority=authority)
    with rolling_funding(root, wallet, openrouter='fixture', deepseek=''):
        assert submit_case(root, plan, request_key='first', authority=authority)

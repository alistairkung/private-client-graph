from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json

import httpx
import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case
from private_client_graph.research.benchmark_v5.evaluation import verify_evaluation
from private_client_graph.research.benchmark_v5.providers import OpenRouter
from private_client_graph.research.benchmark_v5.snapshot import SnapshotSelection, publish_snapshot, release_snapshot
from private_client_graph.research.benchmark_v5.storage import LiveAuthority
from private_client_graph.research.live_accounting import initialize_task
from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.coordinator import rsi_rounds
from private_client_graph.research.coordinator.agent import run_study
from private_client_graph.research.coordinator.authority import ProviderLimits, StudySpec, authorize_study, preview_study
from private_client_graph.research.coordinator.rsi_contracts import RsiStudyPolicy, StandingRequirements
from private_client_graph.research.coordinator.rsi_final import FinalPolicy, preview_final, run_final_fixture
from private_client_graph.research.coordinator.rsi_implementation import ImplementationTransport
from private_client_graph.research.coordinator.study import study_directory, verify_study
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.execution import Observation
from private_client_graph.rsi.git_store import git

from test_benchmark_v5_case import request
from test_benchmark_v5_semantic_evidence import APPROVED, INHERITED, DocumentaryVariants, candidate, judgment
from test_coordinator_rsi_implementation import _no_provider, _owner_grant, _stubs
from test_research_coordinator import call, round_plan


def _authorization(root, policy, **overrides):
    spec = StudySpec(**({
        'objective': 'Improve the baseline’s application behaviour.',
        'desired_cases': 1,
        'attempts': 100,
        'max_usd': '51',
        'deadline': datetime.now(timezone.utc) + timedelta(minutes=15),
        'case_policy': request() if policy.mode != 'fixed' else None,
        'provider_limits': ProviderLimits(deepseek=35, openrouter=16),
        'rsi_study': policy,
    } | overrides))
    plan = preview_study(spec)
    authorize_study(root, spec, approved_digest=plan.digest, approval_reference='provider-free fixture')
    return plan


def intervention_plan(*, guard_fails=False):
    result = round_plan()
    del result['baseline'], result['treatment']
    result['hypothesis']['observations'] = ['The sealed starting application underdelivers trust appointments.']
    result['hypothesis']['contrast'] = 'Evaluate the same histories with the committed delivery intervention.'
    result['intervention'] = {
        'specification': 'Improve appointment delivery on ordinary trust records.',
        'acceptance': ['Preserve the application contract on an empty extraction.'],
        'parent_rationale': 'Begin with the admitted incumbent.',
        'uncertainty': 'Compare this matched fixture without claiming independent population generalization.',
    }
    result['judge_calls'] = 1
    result['run_seconds'] = 30
    if guard_fails:
        result['guardrails'] = {'minimum_false_positive_removals': 1}
    return result


def _development_snapshot(root):
    admission = submit_case(root, preflight_case(request()), request_key='fixed-development')
    assert continue_case(root, admission, DocumentaryVariants()).disposition == 'admitted'
    return publish_snapshot(root, SnapshotSelection(case_ids=(admission,), rationale='Owner-fixed development cohort'))


def _coding_exchange(dispatched):
    def send(request):
        assert request.url.host == 'api.deepseek.com'
        dispatched.append(request)
        packet = {'model': 'deepseek-v4-pro', 'choices': [],
                  'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
        return httpx.Response(200, content=f'data: {json.dumps(packet)}\n\ndata: [DONE]\n\n')

    return httpx.MockTransport(send)


@pytest.mark.parametrize(('mode', 'guard_fails'), [('fixed', False), ('generated', False), ('fixed', True)])
def test_agent_selected_rsi_rounds_use_one_native_loop(tmp_path, monkeypatch, mode, guard_fails):
    root = tmp_path / 'study'
    template = _owner_grant(tmp_path)
    snapshot = _development_snapshot(root) if mode == 'fixed' else None
    policy = RsiStudyPolicy(mode=mode, fixed_snapshot=snapshot.digest if snapshot else None, fixture=True,
        repository=template.repository, baseline=template.request.parent, baseline_tree=template.parent_tree,
        image=template.image, regression_tests=3, implementation_attempts=2,
        standing=StandingRequirements(graph_f1=0.5, evidence_adjusted_f1=0.5, maximum_unavailable=0))
    _authorization(root, policy, staged_case_capacity=mode == 'generated')
    _stubs(monkeypatch)
    dispatched, projections, judgments = [], [], []
    experiment = intervention_plan(guard_fails=guard_fails)
    selected = [
        call('inspect_document', path='private_client_graph/candidate.py'),
        call('commit_round', **experiment),
        call('implement_rsi', stage='implementation', round_id='first'),
    ]
    if mode == 'generated':
        selected += [call('commission', round_id='first', cohort='target', slot='one', brief='An operative appointment.'),
            call('await_case', round_id='first', slot='one'),
            call('assess_case', round_id='first', slot='one', eligible=True, rationale='The deed gives the appointment.',
                 evidence=[{'source_id': 'deed', 'quote': APPROVED}])]
    selected += [call('evaluate', round_id='first'),
        call('promote_candidate', round_id='first', rationale='The eligible matched architecture is better.'),
        call('record_research', topic='checkpoint_decision', decision='Consider an alternative research direction.')]
    follow_up = intervention_plan()
    follow_up['round_id'] = 'second'
    follow_up['intervention'] |= {'parent': policy.baseline, 'parent_rationale': 'Isolate the alternate mechanism.',
                                  'specification': 'Investigate a different document handling mechanism.'}
    selected += [call('commit_round', **follow_up),
        call('close_round', round_id='second', rationale='The alternate comparison has no transport fixture.'),
        call('finish', reason='no_useful_action', interpretation='No other contrast fits this fixture study.')]
    replies = iter(selected)

    def reason(packet):
        tools = {entry['function']['name'] for entry in packet.tools}
        assert ('commission' in tools) == (mode == 'generated')
        assert 'inspect_history' not in tools
        assert not packet.payload['permitted_designs']
        assert 'approved_history' not in packet.payload['brief']
        assert packet.payload['brief']['revision'] == policy.baseline
        projections.append(packet.payload)
        result = next(replies)
        assert result.tool_calls[0]['function']['name'] in tools
        return result.model_copy(update={
            'generation_id': f'fixture-reason-{len(projections)}', 'model': packet.route.model,
            'provider': 'OpenAI', 'usd': Decimal('0.001'),
        })

    def graph(repository, runtime, sources, model, limit, deadline, completion):
        assert repository == policy.repository and runtime.image == policy.image
        assert len(sources) == 1
        final_source = 'Elise Vale' in sources[0].text
        quote = _final_text(INHERITED) if final_source else INHERITED
        assert quote in sources[0].text
        payload = {'relationships': []} if runtime.candidate == policy.baseline else candidate(quote)(None).payload
        if final_source:
            payload = json.loads(_final_text(json.dumps(payload)))
        return Observation(sources_sha256=value_digest([source.model_dump(mode='json') for source in sources]),
                           prediction=SourcedExtractionResult.model_validate(payload), outcome='scored', exchanges=())

    def semantic(packet):
        judgments.append(packet)
        return judgment(packet)

    def independent_acceptance(intervention):
        assert intervention.specification == experiment['intervention']['specification']
        return template.test_authority.acceptance

    monkeypatch.setattr(rsi_rounds, 'execute', graph)
    with httpx.Client(transport=_coding_exchange(dispatched)) as client:
        status = run_study(root, reason=reason, case_provider=DocumentaryVariants() if mode == 'generated' else _no_provider,
            candidate=_no_provider, judge=semantic,
            rsi_transport=ImplementationTransport(client, 'substituted-token', acceptance=independent_acceptance),
            rsi_graphs=rsi_rounds.GraphTransport(_no_provider))
    assert status['terminal']['reason'] == 'no_useful_action', status
    assert len(dispatched) == len(judgments) == 1
    assert len(projections) == len(selected)
    verified = verify_study(root)
    result = verified['rounds']['first']
    assert result['evidence_scope'] == ('fixed_development' if mode == 'fixed' else 'fresh_commissioned')
    assert result['hypothesis_disposition'] == 'supported'
    assert result['intervention_success'] == ('failed' if guard_fails else 'passed')
    assert result['promotion_eligibility'] == ('ineligible' if guard_fails else 'eligible')
    assert status['rsi']['incumbent'] == (policy.baseline if guard_fails else result['candidate'])
    assert len(verified['promotions']) == int(not guard_fails)
    assert len(verified['research_notes']) == 1
    assert verified['rounds']['second']['verdict'] == 'inconclusive'
    second = read_record(study_directory(root) / 'rounds' / 'second' / 'lineage.json')
    assert second['parent'] == policy.baseline and second['incumbent'] == status['rsi']['incumbent']
    job = study_directory(root) / rsi_rounds.job_key('first')
    assert read_record(job / 'grant.json')['request']['intervention'] == experiment['intervention']['specification']
    assert git(policy.repository, 'rev-parse', f"{result['candidate']}^").decode().strip() == policy.baseline

    final_root = tmp_path / 'owner-final'
    selected = _final_snapshot(final_root)
    final = FinalPolicy(snapshot=selected.digest, rationale='Compare sealed architectures on an independent history.',
                        minimum_graph_delta=0.1, minimum_evidence_delta=0.1, task_attempts=100, judge_calls_per_arm=1,
                        seconds_per_arm=30, provider_limits=ProviderLimits(deepseek=12, openrouter=12))
    projections_before = list(projections)
    final_grant = preview_final(root, final_root, final, owner_reference='fixture-final-owner')
    if guard_fails:
        assert final_grant['outcome'] == 'no_eligible_finalist'
        assert not (final_root / 'rsi-final-grant.json').exists()
    else:
        with pytest.raises(ValueError, match='owner authorization'):
            preview_final(root, final_root, final, owner_reference='development-agent')
        final_result = run_final_fixture(root, final_root, final, owner_reference='fixture-final-owner',
            approved_digest=final_grant['digest'], graphs=rsi_rounds.GraphTransport(_no_provider), judge=semantic)
        assert final_result['outcome'] == 'criteria_met'
        run_id = final_result['comparison']['right']['run_id']
        with pytest.raises(ValueError, match='owner authority'):
            verify_evaluation(final_root, run_id)
        assert len(judgments) == 2
        assert run_final_fixture(root, final_root, final, owner_reference='fixture-final-owner',
            approved_digest=final_grant['digest'], graphs=rsi_rounds.GraphTransport(_no_provider),
            judge=lambda _: pytest.fail('Final judgment must replay without a new dispatch')) == final_result
        release_snapshot(final_root, selected.digest, owner_reference='fixture-final-owner')
        with pytest.raises(ValueError, match='unreleased'):
            preview_final(root, final_root, final, owner_reference='fixture-final-owner')
    assert projections == projections_before
    assert 'Elise Vale' not in json.dumps(projections)
    assert not (root / 'rsi-final-grant.json').exists()


def _final_text(text):
    return text.replace('Marta Bell', 'Elise Vale').replace('Alder Trust', 'Larch Trust')


class _FinalDocumentaryVariants(DocumentaryVariants, OpenRouter):
    def __init__(self):
        pass

    def __call__(self, packet):
        response = super().__call__(packet)
        return response.model_copy(update={'output': json.loads(_final_text(json.dumps(response.output)))})


def _final_snapshot(root):
    root.mkdir(mode=0o700)
    initialize_task(root, 'Separate provider-free owner fixture')
    plan = preflight_case(request(visibility='untouched'))
    owner = 'fixture-final-owner'
    identity = submit_case(root, plan, request_key='final-history',
        authority=LiveAuthority(plan_digest=plan.digest, task_cap=100, approval_reference=owner))
    assert continue_case(root, identity, _FinalDocumentaryVariants(), owner_reference=owner).disposition == 'admitted'
    return publish_snapshot(root, SnapshotSelection(case_ids=(identity,), purpose='untouched',
        rationale='Independent owner fixture'), owner_reference=owner)



def test_uncertain_intervention_does_not_dispatch_twice(tmp_path, monkeypatch):
    root = tmp_path / 'study'
    template = _owner_grant(tmp_path)
    snapshot = _development_snapshot(root)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=snapshot.digest, fixture=True,
        repository=template.repository, baseline=template.request.parent, baseline_tree=template.parent_tree,
        image=template.image, regression_tests=3, implementation_attempts=2,
        standing=StandingRequirements(graph_f1=0.5, evidence_adjusted_f1=0.5, maximum_unavailable=0))
    _authorization(root, policy)

    def interrupted():
        raise KeyboardInterrupt

    _stubs(monkeypatch, after_delivery=interrupted)
    replies = iter([call('commit_round', **intervention_plan()),
                    call('implement_rsi', stage='implementation', round_id='first')])
    dispatched = []
    with httpx.Client(transport=_coding_exchange(dispatched)) as client:
        arguments = {'case_provider': _no_provider, 'candidate': _no_provider, 'judge': _no_provider,
            'rsi_transport': ImplementationTransport(client, 'substituted-token',
                acceptance=lambda _: template.test_authority.acceptance),
            'rsi_graphs': rsi_rounds.GraphTransport(_no_provider)}
        with pytest.raises(KeyboardInterrupt):
            run_study(root, reason=lambda _: next(replies), **arguments)
        resume = iter([call('close_round', round_id='first', rationale='Preserve the interrupted implementation.'),
                       call('finish', reason='no_useful_action', interpretation='No comparable treatment delivered.')])
        status = run_study(root, reason=lambda _: next(resume), **arguments)
    assert len(dispatched) == 1
    assert status['terminal']['reason'] == 'no_useful_action'
    receipt = verify_study(root)['rsi_implementations'][rsi_rounds.job_key('first')]
    assert receipt['state'] == 'interrupted' and receipt['reserved_attempts'] == 1
    assert status['rsi']['incumbent'] == policy.baseline

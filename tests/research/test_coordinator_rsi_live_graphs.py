"""Protected live graph execution with an offline candidate and HTTP transport."""

import json
from types import SimpleNamespace

import httpx
import pytest

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.benchmark_v5.protected_rsi import (
    ProtectedPair, load_rsi_graph_observations, precommit_rsi_pair, read_rsi_publication,
)
from private_client_graph.research.benchmark_v5.snapshot import load_cases, publish_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.coordinator import rsi_contracts, rsi_live_graphs
from private_client_graph.research.coordinator.authority import Budget, CapacityError, ProviderLimits, graph_budget
from private_client_graph.research.coordinator.contracts import RoundPlan
from private_client_graph.research.coordinator.rsi_contracts import LiveFixedPolicy, RsiStudyPolicy, StandingRequirements
from private_client_graph.research.coordinator.rsi_rounds import baseline_runtime, job_key
from private_client_graph.research.coordinator.study import study_directory
from private_client_graph.research.live_accounting import task_state
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.execution import Admission, Exchange, Observation

from test_benchmark_v5_fixed_development import _selection, v4_archive
from test_coordinator_rsi_implementation import _owner_grant
from test_rsi_improvement_study import _authorization, intervention_plan

_PACKET = {'model': 'deepseek-flash', 'messages': [{'role': 'user', 'content': 'A synthetic graph prompt'}]}
_RESPONSE = {'model': 'deepseek-flash', 'choices': [],
             'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}


@pytest.fixture
def live_graph(tmp_path, monkeypatch, v4_archive):
    custody, _, _ = v4_archive
    root = tmp_path / 'study'
    snapshot = publish_snapshot(root, _selection('v4_a0'), v4_custody=custody)
    grant = _owner_grant(tmp_path)
    authority = grant.test_authority
    assert authority is not None and isinstance(authority.acceptance, dict)
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps({key: value.model_dump(mode='json') for key, value in authority.acceptance.items()}))
    acceptance.chmod(0o600)
    monkeypatch.setattr(rsi_contracts, 'HACKATHON_BASELINE', authority.baseline)
    policy = RsiStudyPolicy(mode='fixed', fixed_snapshot=snapshot.digest, repository=grant.repository,
        baseline=authority.baseline, baseline_tree=grant.parent_tree, image=grant.image,
        regression_tests=authority.regression_tests, implementation_attempts=2, graph_calls_per_case=2,
        live=LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
                             judge_calls_per_architecture=1, evaluation_seconds=30, max_rounds=3),
        standing=StandingRequirements(graph_f1=0.5, evidence_adjusted_f1=0.5, maximum_unavailable=0))
    owner = _authorization(root, policy)
    return root, snapshot, owner, baseline_runtime(policy)


def _publish(live_graph, client, *, pair=None, round_id=None, runtime=None):
    root, snapshot, owner, baseline = live_graph
    transport = rsi_live_graphs.LiveGraphTransport(client, 'mock-credential')
    return rsi_live_graphs.publish_live_arm(root, owner, pair, snapshot, runtime or baseline,
        transport, round_id=round_id, seconds=30, protected=Budget(),
        protected_providers=ProviderLimits(), check_dispatch=lambda: None)


def _execute(repository, admission, sources, model, cap, deadline, complete):
    assert model == 'deepseek-flash' and cap == 2
    sources_digest = value_digest([source.model_dump(mode='json') for source in sources])
    try:
        response = complete(_PACKET)
    except BudgetExceeded:
        return Observation(sources_sha256=sources_digest, outcome='provider_failure',
                           exchanges=(Exchange(request=_PACKET, disposition='provider_error'),))
    return Observation(sources_sha256=sources_digest, outcome='scored', prediction={'relationships': []},
                       exchanges=(Exchange(request=_PACKET, response=response, disposition='substituted'),))


def _successful_relay(dispatched):
    def handle(request):
        data = json.loads(request.content)
        assert request.url.host == 'api.deepseek.com'
        assert data['model'] == 'deepseek-flash' and data['stream'] is False
        assert data['max_tokens'] == 2048 and data['thinking'] == {'type': 'disabled'}
        dispatched.append(data)
        return httpx.Response(200, json=_RESPONSE)

    return httpx.MockTransport(handle)


def test_live_graph_publishes_once_and_verifies_the_retained_response(live_graph, monkeypatch):
    root, snapshot, _, baseline = live_graph
    monkeypatch.setattr(rsi_live_graphs, 'execute', _execute)
    dispatched = []
    with httpx.Client(transport=_successful_relay(dispatched)) as client:
        digest = _publish(live_graph, client)
        assert _publish(live_graph, client) == digest
    assert len(dispatched) == 1
    publication = read_rsi_publication(root, digest)
    assert publication.pair is None and publication.live is not None
    assert publication.live.runtime == baseline
    observation, = publication.observations.values()
    assert observation.paid_calls == 1 and observation.expenditure_usd is None
    state, outcome = load_rsi_graph_observations(root, digest, snapshot, load_cases(root, snapshot))['v4_a0']
    assert state is not None and outcome == 'scored'
    coordinator = study_directory(root)
    operation = rsi_live_graphs.graph_operation(baseline)
    assert read_record(coordinator / 'settled' / f'{operation}.json') == graph_budget(1).model_dump(mode='json')
    assert task_state(coordinator.parent)['used'] == 1

    receipt = coordinator / operation / 'receipts' / f'{observation.provider_attempts[0]}.response.json'
    retained = read_record(receipt)
    retained['body'] += '\n'
    receipt.write_text(json.dumps(retained))
    with pytest.raises(JournalIntegrityError, match='retained response'):
        load_rsi_graph_observations(root, digest, snapshot, load_cases(root, snapshot))


def test_failed_live_graph_retains_the_attempt_and_has_no_canonical_state(live_graph, monkeypatch):
    root, snapshot, _, _ = live_graph
    monkeypatch.setattr(rsi_live_graphs, 'execute', _execute)
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503))) as client:
        digest = _publish(live_graph, client)
    observation, = read_rsi_publication(root, digest).observations.values()
    assert observation.paid_calls == 1
    rows = load_rsi_graph_observations(root, digest, snapshot, load_cases(root, snapshot))
    assert rows == {'v4_a0': (None, 'provider_failure')}


def test_relay_enforces_the_case_cap_even_when_the_candidate_keeps_requesting(live_graph, monkeypatch):
    root, _, _, _ = live_graph

    def exceed_cap(repository, admission, sources, model, cap, deadline, complete):
        exchanges = [Exchange(request=_PACKET, response=complete(_PACKET), disposition='substituted')
                     for _ in range(cap)]
        with pytest.raises(BudgetExceeded, match='Case graph cap'):
            complete(_PACKET)
        exchanges.append(Exchange(request=_PACKET, disposition='provider_error'))
        return Observation(sources_sha256=value_digest([source.model_dump(mode='json') for source in sources]),
                           outcome='provider_failure', exchanges=tuple(exchanges))

    monkeypatch.setattr(rsi_live_graphs, 'execute', exceed_cap)
    dispatched = []
    with httpx.Client(transport=_successful_relay(dispatched)) as client:
        digest = _publish(live_graph, client)
    observation, = read_rsi_publication(root, digest).observations.values()
    assert observation.paid_calls == len(dispatched) == 2
    assert len(observation.exchanges) == 3


def test_closed_study_cannot_start_an_arm(live_graph):
    root, _, _, baseline = live_graph
    directory = study_directory(root)
    put_record(directory / 'terminal.json', {'reason': 'owner_cancelled'})
    dispatched = []
    with httpx.Client(transport=_successful_relay(dispatched)) as client:
        with pytest.raises(CapacityError, match='closed live graph dispatch'):
            _publish(live_graph, client)
    assert dispatched == []
    assert not (directory / 'capacity' / f'{rsi_live_graphs.graph_operation(baseline)}.json').exists()


def test_interrupted_case_is_settled_without_reissuing(live_graph, monkeypatch):
    root, snapshot, _, baseline = live_graph
    dispatched = []

    def interrupt(repository, admission, sources, model, cap, deadline, complete):
        complete(_PACKET)
        raise KeyboardInterrupt()

    monkeypatch.setattr(rsi_live_graphs, 'execute', interrupt)
    with httpx.Client(transport=_successful_relay(dispatched)) as client:
        with pytest.raises(KeyboardInterrupt):
            _publish(live_graph, client)
        rsi_live_graphs.reconcile_live_graphs(root)
        digest = _publish(live_graph, client)
    assert len(dispatched) == 1
    observation, = read_rsi_publication(root, digest).observations.values()
    assert observation.outcome == 'uncertain' and observation.paid_calls == 1
    assert not observation.exchanges
    assert load_rsi_graph_observations(root, digest, snapshot, load_cases(root, snapshot)) == {'v4_a0': (None, 'uncertain')}
    operation = rsi_live_graphs.graph_operation(baseline)
    assert read_record(study_directory(root) / 'settled' / f'{operation}.json') == graph_budget(1).model_dump(mode='json')


def test_live_candidate_publication_can_be_reused_as_another_rounds_comparator(live_graph, monkeypatch):
    root, snapshot, _, baseline = live_graph
    directory = study_directory(root)
    treatment = Admission(candidate='e' * 40, parent=baseline.candidate, tree='d' * 40, image=baseline.image)
    next_arm = Admission(candidate='b' * 40, parent=treatment.candidate, tree='c' * 40, image=baseline.image)

    def commit_pair(round_id, before, after):
        plan = RoundPlan.model_validate(intervention_plan() | {'round_id': round_id})
        record = plan.model_dump(mode='json')
        commitment = value_digest(record)
        lineage = {'comparator': before.candidate, 'parent': after.parent}
        round_directory = directory / 'rounds' / round_id
        put_record(round_directory / 'lineage.json', lineage)
        put_record(round_directory / 'plan.json',
                   {'plan': record, 'digest': commitment, 'lineage': value_digest(lineage)})
        pair = ProtectedPair(snapshot=snapshot.digest, baseline=before, treatment=after, commitment=commitment)
        precommit_rsi_pair(root, pair)
        return pair

    first = commit_pair('first', baseline, treatment)
    second = commit_pair('second', treatment, next_arm)
    put_record(directory / job_key('first') / 'trusted-tests.json', {'target': treatment.model_dump(mode='json')})

    def verify_implementation(root, directory, owner, *, key):
        assert key == job_key('first')
        seal = SimpleNamespace(disposition='passed', trusted_tests='a' * 64, candidate=treatment.candidate)
        return SimpleNamespace(implementation=seal)

    monkeypatch.setattr(rsi_live_graphs, 'verify_implementation', verify_implementation)
    monkeypatch.setattr(rsi_live_graphs, 'execute', _execute)
    dispatched = []
    with httpx.Client(transport=_successful_relay(dispatched)) as client:
        with pytest.raises(ValueError, match='Only the independently admitted treatment'):
            _publish(live_graph, client, pair=second, round_id='second', runtime=treatment)
        digest = _publish(live_graph, client, pair=first, round_id='first', runtime=treatment)
        assert _publish(live_graph, client, pair=second, round_id='second', runtime=treatment) == digest
    assert len(dispatched) == 1

    lineage = directory / 'rounds' / 'first' / 'lineage.json'
    lineage.write_text(json.dumps(read_record(lineage) | {'comparator': next_arm.candidate}))
    with pytest.raises(JournalIntegrityError, match='committed intervention and lineage'):
        load_rsi_graph_observations(root, digest, snapshot, load_cases(root, snapshot))

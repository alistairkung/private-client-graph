"""Run fixed RSI graph arms under shared Coordinator and provider authority."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property, partial
import json
from pathlib import Path
import re
from time import monotonic, time
from typing import Literal

import httpx

from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.benchmark_v5.protected_rsi import (
    GraphPublication, LiveGraphBinding, ProtectedPair, publish_rsi_graph, read_protected_pair, runtime_digest,
)
from private_client_graph.research.benchmark_v5.snapshot import Snapshot, load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, put_record, read_record
from private_client_graph.research.live_accounting import (
    authorize_external_invocation, finish_external_attempt, read_task, reserve_external_attempt,
)
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.provider_funding import funds_for
from private_client_graph.rsi.deepseek_relay import DeepSeekRelay, constrained_request, response_usage
from private_client_graph.rsi.execution import Admission, Observation, execute
from private_client_graph.rsi.live_authority import INPUT_LIMIT, Phase, allowance, runtime_commitments

from .authority import (
    Budget, CapacityError, ProviderLimits, StudyPlan, graph_budget, open_grant, reserve_capacity, settle_capacity,
    study_ledger,
)
from .contracts import RoundPlan
from .rsi_follow_on_checks import checked_extraction
from .rsi_implementation import verify_implementation


@dataclass(frozen=True, repr=False)
class LiveGraphTransport:
    client: httpx.Client
    api_key: str


def graph_operation(runtime: Admission) -> str:
    return f'rsi-graph-{runtime.candidate}'


def publish_live_arm(root: Path, owner: StudyPlan, pair: ProtectedPair | None, snapshot: Snapshot,
                     runtime: Admission, transport: LiveGraphTransport, *, round_id: str | None, seconds: int,
                     protected: Budget, protected_providers: ProviderLimits | None,
                     check_dispatch: Callable[[], None]) -> str:
    """Reuse a frozen runtime publication or execute it once on the approved roster."""
    policy = owner.spec.rsi_study
    if policy is None:
        raise ValueError('An owner-approved fixed RSI study is required')
    binding = LiveGraphBinding(grant=owner.digest, snapshot=snapshot.digest, runtime=runtime,
        operation=graph_operation(runtime), round_id=round_id, triggering_pair=pair.digest if pair else None,
        cases=tuple(case for case, _ in snapshot.roster),
        calls_per_case=policy.graph_calls_per_case, seconds=seconds)
    if policy.live and policy.live.retained_measurements and pair is None:
        from .rsi_retained_source import source_baseline

        check_dispatch()
        source = source_baseline(owner, snapshot)
        publication = GraphPublication(admission=runtime_digest(binding.runtime), snapshot=snapshot.digest,
                                      observations=source.observations, live=binding,
                                      retained_baseline=source.digest)
        return publish_rsi_graph(root, publication, approved_digest=publication.digest)
    if policy.live is not None and policy.live.baseline_recovery is not None and pair is None:
        from .rsi_baseline_recovery import publish_recovered_graphs

        check_dispatch()
        return publish_recovered_graphs(root, owner, binding, snapshot, policy.live.baseline_recovery)
    job = _GraphJob(root, owner, binding)
    job.directory.mkdir(mode=0o700, exist_ok=True)
    with locked(job.directory / '.graph.lock'):
        _check_pair(job, pair)
        if job.request.exists():
            retained = LiveGraphBinding.model_validate(read_record(job.request)['binding'])
            current = binding.model_copy(update={
                'round_id': retained.round_id, 'triggering_pair': retained.triggering_pair,
            })
            if retained != current:
                raise JournalIntegrityError('Retained graph authority differs from the requested arm')
            job = _GraphJob(root, owner, retained)
        elif runtime.candidate != policy.baseline and (pair is None or runtime != pair.treatment):
            raise ValueError('Only the independently admitted treatment can start a new candidate graph arm')
        elif runtime.candidate == policy.baseline and pair is not None:
            raise ValueError('Start the frozen baseline independently before the RSI rounds')
        cases = load_cases(root, verify_snapshot(root, snapshot.digest))
        approval = _check_job(job, snapshot)

        def require_dispatch() -> None:
            if (job.coordinator / 'terminal.json').exists():
                raise CapacityError('The study has closed live graph dispatch')
            check_dispatch()

        if not job.request.exists():
            require_dispatch()
            _start(job, protected, protected_providers)
        authorization, end = _verified_authorization(job, approval)
        if not job.settlement.exists():
            deadline = monotonic() + max(0, end - time())
            for case in cases:
                _observe_case(job, case.case_id, list(case.reference.sources), transport, authorization,
                              deadline, require_dispatch)
        return _publish_from_receipts(job, snapshot, authorization)


def verify_live_graph_receipts(root: Path, publication: GraphPublication, snapshot: Snapshot) -> None:
    binding = publication.live
    assert binding is not None
    owner, _ = open_grant(root)
    job = _GraphJob(root, owner, binding)
    # Historical Evaluation donors retain their own runner commitment.
    approval = _check_job(job, snapshot, require_current_runtime=False)
    authorization, _ = _verified_authorization(job, approval)
    observations, budget = _verified_observations(job, authorization)
    if (publication.admission != runtime_digest(binding.runtime) or observations != publication.observations
            or read_record(job.settlement) != budget.model_dump(mode='json')):
        raise JournalIntegrityError('Live RSI graph publication differs from its verified receipts or settlement')


def reconcile_live_graphs(root: Path) -> None:
    """Seal interrupted graph work and settle its reservations without dispatch."""
    owner, approval = open_grant(root)
    directory = study_ledger(root) / 'coordinator'
    for request in sorted(directory.glob('rsi-graph-*/request.json')):
        binding = LiveGraphBinding.model_validate(read_record(request)['binding'])
        job = _GraphJob(root, owner, binding)
        if request != job.request:
            raise JournalIntegrityError('Retained live graph request is outside its operation custody')
        with locked(job.directory / '.graph.lock'):
            if job.settlement.exists():
                continue
            snapshot = verify_snapshot(root, binding.snapshot)
            _check_job(job, snapshot)
            authorization, _ = _verified_authorization(job, approval)
            for case in load_cases(root, snapshot):
                if not job.observation(case.case_id).exists():
                    _retain_uncertain(job, case.case_id, list(case.reference.sources), authorization)
            _publish_from_receipts(job, snapshot, authorization)


@dataclass(frozen=True)
class _GraphJob:
    root: Path
    owner: StudyPlan
    binding: LiveGraphBinding

    @cached_property
    def ledger(self) -> Path:
        return study_ledger(self.root)

    @property
    def coordinator(self) -> Path:
        return self.ledger / 'coordinator'

    @property
    def directory(self) -> Path:
        directory = self.coordinator / self.binding.operation
        if directory.is_symlink():
            raise JournalIntegrityError('Live RSI graph operation cannot be relocated')
        return directory

    @property
    def request(self) -> Path:
        return self.directory / 'request.json'

    @property
    def settlement(self) -> Path:
        return self.coordinator / 'settled' / f'{self.binding.operation}.json'

    @property
    def phase(self) -> Phase:
        return 'parent' if self.binding.runtime.parent is None else 'candidate'

    @property
    def bound(self) -> Budget:
        return graph_budget(len(self.binding.cases) * self.binding.calls_per_case)

    @property
    def purpose(self) -> str:
        return f'Coordinator RSI graph {self.binding.digest}'

    def case_start(self, case_id: str) -> Path:
        return self.directory / 'case-starts' / f'{case_id}.json'

    def observation(self, case_id: str) -> Path:
        return self.directory / 'observations' / f'{case_id}.json'

    def attempt_ids(self, case_id: str) -> tuple[str, ...]:
        return tuple(value_digest([self.binding.digest, case_id, index])[:32]
                     for index in range(self.binding.calls_per_case))


def baseline_runtime_for(owner: StudyPlan) -> Admission:
    from .rsi_rounds import baseline_runtime

    assert owner.spec.rsi_study
    return baseline_runtime(owner.spec.rsi_study)


def verify_retained_baseline(root: Path, publication: GraphPublication, snapshot: Snapshot) -> None:
    from .rsi_retained_source import source_baseline

    owner, _ = open_grant(root)
    binding = publication.live
    if binding is None or binding.triggering_pair is not None or binding.runtime != baseline_runtime_for(owner):
        raise JournalIntegrityError('Retained baseline must use the exact sealed comparator')
    _check_job(_GraphJob(root, owner, binding), snapshot, require_current_runtime=False)
    original = source_baseline(owner, snapshot)
    if (publication.admission != runtime_digest(binding.runtime) or publication.retained_baseline != original.digest
            or publication.observations != original.observations):
        raise JournalIntegrityError('Retained baseline differs from its original verified Evaluation')


def _check_pair(job: _GraphJob, pair: ProtectedPair | None) -> RoundPlan | None:
    binding = job.binding
    if pair is None:
        if binding.runtime.parent is not None or binding.round_id is not None:
            raise ValueError('A candidate graph arm requires the precommitted RSI comparison')
        return None
    if (read_protected_pair(job.root, pair.digest) != pair or pair.snapshot != binding.snapshot
            or binding.runtime not in (pair.baseline, pair.treatment) or binding.round_id is None):
        raise ValueError('The live RSI graph arm differs from its precommitted comparison')
    policy = job.owner.spec.rsi_study
    retained = policy.live.retained_measurements if policy and policy.live else None
    round_id = binding.round_id
    if retained:
        from .rsi_retained_source import source_attempt

        attempt = retained.by_job(round_id)
        _, target, directory = source_attempt(job.owner, attempt)
        if pair.treatment != target or pair.baseline != baseline_runtime_for(job.owner):
            raise JournalIntegrityError('Retained pair differs from its exact original comparator and candidate')
        round_id = attempt.round_id
    else:
        directory = job.coordinator / 'rounds' / round_id
    record = read_record(directory / 'plan.json')
    plan = RoundPlan.model_validate(record['plan'])
    lineage = read_record(directory / 'lineage.json')
    if (plan.round_id != round_id or plan.intervention is None
            or value_digest(plan.model_dump(mode='json')) != record['digest']
            or record['digest'] != pair.commitment or value_digest(lineage) != record['lineage']
            or lineage['comparator'] != pair.baseline.candidate or lineage['parent'] != pair.treatment.parent):
        raise JournalIntegrityError('The protected pair differs from the committed intervention and lineage')
    return plan


def _check_job(job: _GraphJob, snapshot: Snapshot, *, require_current_runtime: bool = True) -> str:
    from .rsi_rounds import baseline_runtime, measurement_runtime, selected_job

    owner, approval = open_grant(job.root)
    policy = owner.spec.rsi_study
    binding = job.binding
    runtime = binding.runtime
    if (owner != job.owner or owner.digest != binding.grant or policy is None or policy.live is None
            or policy.mode != 'fixed' or policy.fixed_snapshot != snapshot.digest
            or not snapshot.selection.v4_development or snapshot.digest != binding.snapshot
            or owner.spec.provider_limits is None or owner.rsi_runtime is None
            or (require_current_runtime and owner.rsi_runtime != runtime_commitments())
            or binding.cases != tuple(case for case, _ in snapshot.roster)
            or len(binding.cases) != owner.spec.desired_cases or binding.seconds != policy.live.evaluation_seconds
            or binding.calls_per_case != policy.graph_calls_per_case or binding.operation != graph_operation(runtime)):
        raise ValueError('Live RSI graphs require the exact owner-approved development policy and roster')
    if runtime.candidate == policy.baseline:
        if runtime != baseline_runtime(policy) or binding.round_id is not None or binding.triggering_pair is not None:
            raise ValueError('Live RSI baseline graph requires the sealed Hackathon Baseline')
    else:
        if binding.round_id is None or binding.triggering_pair is None:
            raise ValueError('A treatment graph requires its original precommitted pair')
        pair = read_protected_pair(job.root, binding.triggering_pair)
        if pair.treatment != runtime:
            raise JournalIntegrityError('Live RSI treatment graph differs from its triggering pair')
        round_plan = _check_pair(job, pair)
        assert round_plan is not None
        if policy.live.retained_measurements:
            if binding.seconds != round_plan.run_seconds:
                raise JournalIntegrityError('Retained Evaluation differs from the original time limit')
            return approval
        key = selected_job(job.coordinator, binding.round_id, policy)
        result = verify_implementation(job.root, job.coordinator, owner, key=key).implementation
        if (result is None or not policy.live.allows_measurement(result)
                or runtime.candidate != result.candidate or binding.seconds != round_plan.run_seconds
                or runtime != Admission.model_validate(read_record(job.coordinator / key / 'trusted-tests.json')['target'])):
            raise ValueError('Live RSI graph requires the exact independently admitted treatment')
        confirmed = policy.live.confirmed_execution
        if confirmed is not None and confirmed.resume_before_coding:
            from .rsi_confirmed import require_candidate_review

            require_candidate_review(job.coordinator / 'rounds' / binding.round_id, owner, result)
        if policy.live.evaluates_before_review:
            if runtime != measurement_runtime(job.coordinator, binding.round_id, policy, result):
                raise JournalIntegrityError('Live RSI runtime differs from the measurement admission')
        elif policy.live.campaign:
            from .rsi_campaign_review import require_campaign_review

            require_campaign_review(job.root, job.coordinator / 'rounds' / binding.round_id, owner, result)
    return approval


def _start(job: _GraphJob, protected: Budget, protected_providers: ProviderLimits | None) -> None:
    binding = job.binding
    authority = reserve_capacity(job.root, binding.operation, binding.digest, job.bound, kind='rsi_graph',
                                 protected=protected, protected_providers=protected_providers)
    path = job.directory / 'authority.json'
    if not path.exists():
        external = authorize_external_invocation(job.root, purpose=job.purpose, task_cap=authority.task_cap,
            invocation_cap=job.bound.attempts, approval_reference=authority.approval_reference)
        put_record(path, {'authorization': external['authorization']})
    put_record(job.request, {'binding': binding.model_dump(mode='json')})


def _verified_authorization(job: _GraphJob, approval: str) -> tuple[str, float]:
    authorization = read_record(job.directory / 'authority.json')['authorization']
    if not isinstance(authorization, str) or re.fullmatch(r'external-[a-f0-9]{32}', authorization) is None:
        raise JournalIntegrityError('Invalid live RSI graph authorization identity')
    task = read_task(job.root)
    shared = read_record(job.ledger / 'authorizations' / f'{authorization}.json')
    local = read_record(job.root / 'external-invocations' / authorization / 'authorization.json')
    expected = {'authorization': authorization, 'kind': 'external', 'task_id': task['task_id'],
                'purpose': job.purpose, 'task_cap': job.owner.spec.attempts,
                'invocation_cap': job.bound.attempts, 'approval_reference': approval}
    hold = read_record(job.coordinator / 'capacity' / f'{job.binding.operation}.json')
    bound = {'grant': job.owner.digest, 'kind': 'rsi_graph', 'provider': 'deepseek',
             'bound': job.bound.model_dump(mode='json'), 'digest': job.binding.digest}
    if (shared != local or any(shared.get(key) != value for key, value in expected.items())
            or any(hold.get(key) != value for key, value in bound.items())
            or read_record(job.request)['binding'] != job.binding.model_dump(mode='json')):
        raise JournalIntegrityError('Live RSI graph authorization differs from the exact shared capacity hold')
    deadline = datetime.fromisoformat(shared['created_at']).timestamp() + job.binding.seconds
    return authorization, deadline


def _observe_case(job: _GraphJob, case_id: str, sources: list[Source], transport: LiveGraphTransport,
                  authorization: str, deadline: float, check_dispatch: Callable[[], None]) -> None:
    if job.observation(case_id).exists():
        return
    source_digest = value_digest([source.model_dump(mode='json') for source in sources])
    started = job.case_start(case_id)
    if started.exists() or monotonic() >= deadline or (job.directory / 'stop.json').exists():
        if started.exists() and not (job.directory / 'stop.json').exists():
            put_record(job.directory / 'stop.json', {'reason': 'A prior live graph Case was interrupted'})
        _retain_uncertain(job, case_id, sources, authorization)
        return
    check_dispatch()
    put_record(started, {'sources_sha256': source_digest, 'binding': job.binding.digest})
    ledger = _GraphLedger(job, authorization, iter(job.attempt_ids(case_id)), check_dispatch)
    relay = DeepSeekRelay(transport.client, transport.api_key, ledger, funds=funds_for(job.root))
    phase = job.phase
    integrity_error: JournalIntegrityError | None = None

    def complete(body: dict) -> dict:
        nonlocal integrity_error
        try:
            return json.loads(relay.send(phase, body, deadline=deadline).payload)
        except JournalIntegrityError as error:
            integrity_error = error
            raise

    policy = job.owner.spec.rsi_study
    assert policy is not None
    retained = policy.live.retained_measurements if policy.live else None
    repository = retained.by_job(job.binding.round_id).repository if retained and job.binding.round_id else policy.repository
    classify_exit = policy.live and (
        policy.live.measures_failed_diagnostics or retained and retained.source_round_closure is not None)
    run_candidate = partial(execute, classify_process_exit=True) if classify_exit else execute
    observation = run_candidate(repository, job.binding.runtime, sources, allowance(phase).model,
                                job.binding.calls_per_case, deadline, complete)
    if integrity_error is not None:
        raise integrity_error
    if policy.live and policy.live.confirmed_execution and phase == 'candidate':
        observation = checked_extraction(observation)
    attempts = _case_reservations(job, authorization, case_id)
    observation = observation.model_copy(update={'provider_attempts': attempts,
                                                  'paid_calls': len(attempts), 'expenditure_usd': None})
    put_record(job.observation(case_id), {'observation': observation.model_dump(mode='json'), 'interrupted': False})


def _retain_uncertain(job: _GraphJob, case_id: str, sources: list[Source], authorization: str) -> None:
    attempts = _case_reservations(job, authorization, case_id)
    observation = Observation(sources_sha256=value_digest([source.model_dump(mode='json') for source in sources]),
        outcome='uncertain', exchanges=(), paid_calls=len(attempts), provider_attempts=attempts, expenditure_usd=None)
    put_record(job.observation(case_id), {'observation': observation.model_dump(mode='json'), 'interrupted': True})


def _case_reservations(job: _GraphJob, authorization: str, case_id: str) -> tuple[str, ...]:
    actives = job.attempt_ids(case_id)
    attempts = tuple(identity for identity in actives
                     if (job.ledger / 'reservations' / f'{authorization}-{identity}.json').exists())
    if attempts != actives[:len(attempts)]:
        raise JournalIntegrityError('Live RSI graph attempts are not in the committed Case order')
    return attempts


def _publish_from_receipts(job: _GraphJob, snapshot: Snapshot, authorization: str) -> str:
    observations, budget = _verified_observations(job, authorization)
    if not job.settlement.exists():
        settle_capacity(job.root, job.binding.operation, budget)
    publication = GraphPublication(admission=runtime_digest(job.binding.runtime), snapshot=snapshot.digest,
                                   live=job.binding, observations=observations)
    return publish_rsi_graph(job.root, publication, approved_digest=publication.digest)


def _verified_observations(job: _GraphJob, authorization: str) -> tuple[dict[str, Observation], Budget]:
    shared = job.ledger / 'reservations'
    invocation = job.root / 'external-invocations' / authorization / 'attempts'
    observations = {}
    seen: set[str] = set()
    for case_id in job.binding.cases:
        receipt = read_record(job.observation(case_id))
        interrupted = receipt['interrupted']
        observation = Observation.model_validate(receipt['observation'])
        attempts = _case_reservations(job, authorization, case_id)
        started = job.case_start(case_id)
        if (type(interrupted) is not bool
                or observation.provider_attempts != attempts or observation.paid_calls != len(attempts)
                or observation.expenditure_usd is not None
                or ((attempts or not interrupted) and not started.is_file())
                or (started.exists() and read_record(started) != {
                    'sources_sha256': observation.sources_sha256, 'binding': job.binding.digest})):
            raise JournalIntegrityError('Live RSI graph receipt differs from its frozen Case start or attempts')
        exchanges = _verified_exchanges(job, authorization, attempts)
        if interrupted:
            if observation.outcome != 'uncertain' or observation.prediction is not None or observation.exchanges:
                raise JournalIntegrityError('An interrupted RSI Case can only retain an uncertain observation')
        else:
            _match_exchanges(job.phase, observation, exchanges)
            policy = job.owner.spec.rsi_study
            if (policy and policy.live and policy.live.confirmed_execution and job.phase == 'candidate'
                    and checked_extraction(observation) != observation):
                raise JournalIntegrityError('Confirmed extraction outcome contradicts its trusted provider receipt')
        observations[case_id] = observation
        seen.update(attempts)
    reservations = {path.name.removeprefix(f'{authorization}-').removesuffix('.json')
                    for path in shared.glob(f'{authorization}-*.json')}
    local_ids = {path.name.split('.', 1)[0] for path in invocation.glob('*.json')}
    if reservations != seen or local_ids - seen:
        raise JournalIntegrityError('Live RSI graph receipts do not cover the exact shared attempt inventory')
    return observations, graph_budget(len(seen))


def _verified_exchanges(job: _GraphJob, authorization: str, attempts: tuple[str, ...]
                        ) -> list[tuple[dict, dict | None]]:
    task = read_task(job.root)
    local = job.root / 'external-invocations' / authorization / 'attempts'
    receipts = job.directory / 'receipts'
    exchanges = []
    for attempt in attempts:
        reservation = read_record(job.ledger / 'reservations' / f'{authorization}-{attempt}.json')
        started = local / f'{attempt}.started.json'
        expected = {'attempt_id': attempt, 'authorization': authorization, 'task_id': task['task_id']}
        request = read_record(receipts / f'{attempt}.request.json')
        if (any(reservation.get(key) != value for key, value in expected.items())
                or reservation.get('purpose') != job.purpose or reservation.get('request_sha256') != value_digest(request)
                or (started.exists() and read_record(started) != reservation)
                or constrained_request(job.phase, request) != request):
            raise JournalIntegrityError('Live RSI graph attempt differs from its committed relay request')
        finished = local / f'{attempt}.finished.json'
        response = _verified_response(job.phase, receipts, attempt, started, finished, expected)
        exchanges.append((request, response))
    return exchanges


def _verified_response(phase: Phase, receipts: Path, attempt: str, started: Path, finished: Path,
                       expected: dict) -> dict | None:
    if not finished.exists():
        return None
    record = read_record(finished)
    if (not started.exists() or any(record.get(key) != value for key, value in expected.items())
            or record['outcome'] not in ('completed', 'failed', 'uncertain')):
        raise JournalIntegrityError('Live RSI graph completion differs from its shared reservation')
    if record['outcome'] != 'completed':
        return None
    response = read_record(receipts / f'{attempt}.response.json')
    payload = response['body'].encode()
    usage = response_usage(payload, stream=False, model=allowance(phase).model)
    if (response['stream'] is not False or record.get('artifact_sha256') != checksum(payload)
            or record['usage'] != usage.model_dump()):
        raise JournalIntegrityError('Live RSI graph completion differs from its retained response or usage')
    assert usage.input_tokens is not None and usage.output_tokens is not None
    if usage.input_tokens > INPUT_LIMIT or usage.output_tokens > allowance(phase).output_limit:
        return None
    return json.loads(payload)


def _match_exchanges(phase: Phase, observation: Observation, retained: list[tuple[dict, dict | None]]) -> None:
    exchanges = tuple(exchange for exchange in observation.exchanges if exchange.disposition != 'declined')
    if (len(retained) > len(exchanges) or len(exchanges) - len(retained) > 1
            or any(exchange.disposition != 'provider_error' or exchange.response is not None
                   for exchange in exchanges[len(retained):])
            or any(exchange.request.get('model') != allowance(phase).model or exchange.request.get('stream') is True
                   for exchange in exchanges)):
        raise JournalIntegrityError('Live RSI graph exchanges differ from its provider attempts')
    for exchange, (request, response) in zip(exchanges, retained):
        disposition = 'provider_error' if response is None else 'substituted'
        if (exchange.disposition != disposition or exchange.response != response
                or constrained_request(phase, exchange.request) != request):
            raise JournalIntegrityError('Live RSI graph exchange differs from its verified relay request or response')
    if observation.outcome == 'scored' and any(exchange.disposition != 'substituted'
                                               for exchange in observation.exchanges):
        raise JournalIntegrityError('A scored live RSI graph cannot have a failed exchange')


@dataclass(frozen=True)
class _GraphLedger:
    coding_profile = None

    job: _GraphJob
    authorization: str
    attempts: Iterator[str]
    check_dispatch: Callable[[], None]

    @property
    def root(self) -> Path:
        return self.job.directory

    def serial_dispatch(self):
        return locked(self.root / '.relay.lock')

    def reserve(self, phase: Phase, request: dict) -> str:
        self.check_dispatch()
        if phase != self.job.phase or (self.root / 'stop.json').exists():
            raise BudgetExceeded('The protected live graph arm is closed')
        attempt = next(self.attempts, None)
        if attempt is None:
            raise BudgetExceeded('The protected Case graph cap is exhausted')
        put_record(self.root / 'receipts' / f'{attempt}.request.json', request)
        if not reserve_external_attempt(self.job.root, authorization=self.authorization, attempt_id=attempt,
                                        request_sha256=value_digest(request)):
            raise JournalIntegrityError('A live RSI graph attempt cannot be reissued')
        self.check_dispatch()
        return attempt

    def finish(self, phase: Phase, attempt: str, *, outcome: Literal['completed', 'failed', 'uncertain'],
               usage: TokenUsage | None = None, response_sha256: str | None = None) -> None:
        finish_external_attempt(self.job.root, authorization=self.authorization, attempt_id=attempt,
                                outcome=outcome, usage=usage, artifact_sha256=response_sha256)

    def stop(self, reason: str) -> None:
        put_record(self.root / 'stop.json', {'reason': reason})

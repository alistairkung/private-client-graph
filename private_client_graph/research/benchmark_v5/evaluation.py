"""Frozen v5 binding to the native Run and retained evidence verification."""
from collections.abc import Callable
from contextlib import nullcontext
from decimal import Decimal
from functools import partial
from time import time
from pathlib import Path
from typing import Any, Literal, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from pydantic import Field, TypeAdapter

from benchmark_v3.replay_evidence import _attached_evidence
from private_client_graph.graph import build_canonical_state
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.models import ExtractionResult, GroundTruth, SourcedExtractionResult
from private_client_graph.research.agent_designs import (
    HYBRID_RECONCILIATION, PARALLEL_DISCOVERY, PARALLEL_DISCOVERY_REFLECTOR, AgentDesign,
    agent_design_catalogue, get_agent_design,
)
from private_client_graph.research.artifacts import BudgetExceeded, Bundle, checksum
from private_client_graph.research.evidence_stage import (
    AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, AGENT_PEAK_PRICING, JUDGE_PRICING, PAIR_EVIDENCE_CONTRACT, RELIABILITY_POLICY, EvidenceStage, _maximum,
)
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin, ReflectionOrigin
from private_client_graph.research.inputs import ResearchInput
from private_client_graph.research.metrics import estimate_cost
from private_client_graph.research.parallel_discovery_replay import build_parallel_result, worker_request
from private_client_graph.research.live_accounting import (
    benchmark_stage_grant, plan_digest as native_digest, read_run_authorization, read_task, recover_reservations,
    retained_run_attempts, task_lock, task_state,
)
from private_client_graph.research.provider import (
    ModelRequest, ModelSettings, TokenUsage, invoke_deepseek,
)
from private_client_graph.research.reasoned_reconciliation import require_packet_envelopes
from private_client_graph.research.reconciliation_replay import build_reconciliation_result
from private_client_graph.research.reflection_replay import build_reflection_result, require_reflection_envelopes
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_review import verify_retained_review
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.execution import REQUESTED_CHECKPOINT, Provider
from private_client_graph.research.runner import execute, validate_environment
from private_client_graph.research.semantic_evidence.assessment import (
    SETTINGS, Judge, execute_for_run, freeze, open_plan, verify_judgment_donor,
)
from private_client_graph.research.semantic_evidence.execution_policy import AssessmentStopped
from private_client_graph.research.semantic_evidence.inputs import AssessmentInputs, Item
from private_client_graph.research.semantic_evidence.judging import SYSTEM_PROMPT
from private_client_graph.research.semantic_evidence.reporting import report as canonical_report

from .contracts import Admission, Contract, Key
from .evidence import assessment_directory, assessment_inputs, assessment_items, assessment_report
from .fixed_development import FixedDevelopmentCase
from .protected_rsi import BaselineRecovery, load_rsi_graph_observations, protected_pair, read_rsi_publication
from .snapshot import Snapshot, inspect_snapshot, load_cases, require_unexposed_snapshot, verify_snapshot
from .storage import JournalIntegrityError, LiveAuthority, locked, private_root, put_record, read_record
from ..provider_funding import funds_for
from .upstream import load_upstream, seal_parallel_parent, verify_parallel_publication


class EvaluationRequest(Contract):
    snapshot: str = Field(pattern=r'^[0-9a-f]{64}$')
    design: str = 'extractor-v1'
    design_version: int = 1
    settings: ModelSettings | None = None
    execution_mode: Literal['recorded', 'live'] = 'recorded'
    max_usd: Decimal = Field(default=Decimal(0), ge=0)
    task_cap: int = Field(default=0, ge=0, le=10000)
    seconds: int = Field(default=3600, gt=0)
    judge_calls: int = Field(default=0, ge=0, le=10000)
    reuse_from: tuple[Key, ...] = ()
    upstream_run_id: Key | None = None
    protected_rsi_graph: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$', exclude_if=lambda value: value is None)
    rsi_pair: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$', exclude_if=lambda value: value is None)
    stop_on_unavailable: bool = Field(default=False, exclude_if=lambda value: not value)


class EvaluationPlan(Contract):
    contract: Literal['pcg-v5-pair-assessment-v1'] = 'pcg-v5-pair-assessment-v1'
    request: EvaluationRequest
    run: RunPlan
    maximum_usd: Decimal
    judge_prompt_digest: str
    donor_commitments: dict[str, str] = Field(default_factory=dict)
    response_schema_sha256: str | None = None

    @property
    def digest(self):
        return value_digest(self.model_dump(mode='json'))


class EvaluationResult(Contract):
    run_id: Key
    snapshot: str
    state: Literal['complete', 'cancelled', 'partial']
    graph_state: Literal['complete', 'partial']
    graph_f1: float
    evidence_adjusted_f1: float | None
    evidence_support: float | None
    proof_completion: float | None
    multi_source_coverage: float | None
    true_positive: int
    false_positive: int
    false_negative: int
    annotation_numerator: int
    annotation_denominator: int
    incomplete_recovered: int
    evidence_state: str
    assessment: dict[str, Any]
    execution_stop: str | None = None
    reference_methodology: Literal['consensus_adjudication', 'original_qualification'] = 'consensus_adjudication'
    cases: tuple[dict[str, Any], ...]
    operations: dict[str, Any]


def discover_designs() -> list[dict]:
    rows = []
    for label in agent_design_catalogue():
        design = get_agent_design(label.id, version=label.version)
        parent = None
        mutation = 'candidate extraction and deterministic graph construction'
        if _retained_design(design):
            parent = {'field': 'upstream_run_id', 'design': PARALLEL_DISCOVERY, 'version': 1,
                      'execution_mode': 'live', 'same_snapshot': True, 'same_task': True,
                      'graph_stage': 'complete'}
            mutation = ('remove parent edges with validated exact-edge decisions' if label.id == PARALLEL_DISCOVERY_REFLECTOR else
                        'select worker-anchored relationships and their approved Evidence references')
        rows.append({'design': label.model_dump(mode='json'), 'commitment': design.commit().model_dump(mode='json'),
                     'configuration_schema': ModelSettings.model_json_schema(),
                     'input_mode': design.input_mode, 'execution_modes': design.execution_modes,
                     'fixed_settings': (design.default_settings().model_dump(mode='json')
                                        if parent or label.id == PARALLEL_DISCOVERY else None),
                     'upstream': parent,
                     'response_schema_sha256': design.response_schema_sha256,
                     'supported_on_v5': _supported(design), 'mutation_boundary': mutation})
    return rows


def preflight_evaluation(root: Path, request: EvaluationRequest, *, owner_reference: str | None = None) -> EvaluationPlan:
    plan, _ = _resolve_plan(root, request, owner_reference)
    return plan


def _resolve_plan(root: Path, request: EvaluationRequest,
                  owner_reference: str | None) -> tuple[EvaluationPlan, DiscoveryOrigin | ReflectionOrigin | None]:
    snapshot = inspect_snapshot(root, request.snapshot, owner_reference=owner_reference)
    if request.protected_rsi_graph is not None:
        if request.stop_on_unavailable:
            raise ValueError('A protected RSI Evidence run does not dispatch Reflector Conditions')
        return _resolve_protected_rsi_plan(root, request, snapshot, owner_reference), None
    if request.rsi_pair is not None:
        raise ValueError('An RSI pair requires a protected graph publication')
    design = get_agent_design(request.design, version=request.design_version, selectable_only=True)
    if not _supported(design):
        raise ValueError('This Agent Design is unavailable for Benchmark v5')
    if request.execution_mode not in design.execution_modes:
        raise ValueError('Execution mode is unsupported by the Agent Design')
    if bool(request.upstream_run_id) != _retained_design(design):
        raise ValueError('Only retained review designs require a Parallel Discovery upstream Run')
    inputs = [_candidate_input(case) for case in load_cases(root, snapshot)]
    live = request.execution_mode == 'live'
    judge_calls = request.judge_calls
    if judge_calls and not snapshot.weight.numerator:
        raise ValueError('A snapshot without formal targets cannot authorize judge calls')
    if not live and (judge_calls or request.reuse_from):
        raise ValueError('Recorded evaluation uses exact Evidence only')
    donor_commitments = _donor_commitments(root, request, owner_reference)
    prompt_digest = checksum(SYSTEM_PROMPT.encode())
    stage = _snapshot_stage(snapshot, judge_calls, prompt_digest) if live else None
    task_id = read_task(root)['task_id'] if live else '91'
    settings = request.settings or design.default_settings()
    origin = _resolve_upstream(root, request, inputs, design, task_id, owner_reference)
    if isinstance(origin, ReflectionOrigin):
        require_reflection_envelopes(origin.packets.values(), settings, version=design.label.version)
    elif origin is not None:
        require_packet_envelopes(origin.packets.values(), hybrid=True)
    graph_calls = origin.lineage.eligible_count if origin else len(inputs) * design.workers_per_extraction
    maximum = (stage.maximum_usd(graph_calls) if stage else
               graph_calls * _maximum(AGENT_PEAK_PRICING, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT))
    if live and (request.max_usd < maximum or request.task_cap < graph_calls + judge_calls):
        raise ValueError('Approved cost and call limits must cover the complete candidate and Evidence plan')
    if not live and (request.max_usd or request.task_cap):
        raise ValueError('Recorded execution does not require spending limits')
    run = RunPlan(inputs=inputs, benchmark_v5_sha256=snapshot.digest, agent_design=design.commit(),
                  settings=settings, extractor_version=design.extractor_version,
                  input_mode=design.input_mode, execution_mode=request.execution_mode,
                  fresh_extractions=0 if origin else 1, repetitions=1,
                  kind='live_experiment' if live else 'demonstration',
                  task_id=task_id, task_call_cap=request.task_cap,
                  pricing=AGENT_PEAK_PRICING if live else None,
                  retained_discovery_lineage=origin.lineage if origin else None,
                  stop_on_unavailable=request.stop_on_unavailable,
                  max_calls=graph_calls + judge_calls, invocation_cap=graph_calls, evidence_stage=stage)
    return EvaluationPlan(request=request, run=run, maximum_usd=maximum,
        judge_prompt_digest=prompt_digest, donor_commitments=donor_commitments,
        response_schema_sha256=design.response_schema_sha256), origin


def _resolve_protected_rsi_plan(root: Path, request: EvaluationRequest, snapshot: Snapshot,
                                owner_reference: str | None) -> EvaluationPlan:
    if (request.execution_mode != 'live' or not request.judge_calls or not snapshot.weight.numerator
            or request.settings is not None or request.upstream_run_id is not None
            or (request.design, request.design_version) != ('extractor-v1', 1)):
        raise ValueError('Protected RSI Evaluation requires a separate judge-only allowance on a formal snapshot')
    cases = load_cases(root, snapshot)
    assert request.protected_rsi_graph is not None
    publication = read_rsi_publication(root, request.protected_rsi_graph)
    recovery = publication.baseline_recovery
    if request.rsi_pair is not None and publication.live is None:
        raise ValueError('An explicit live RSI pair requires a live graph publication')
    if recovery is not None and (request.rsi_pair is not None or request.reuse_from):
        raise ValueError('The stopped baseline donor is only available to the independent recovery Evaluation')
    load_rsi_graph_observations(root, request.protected_rsi_graph, snapshot, cases)
    prompt_digest = checksum(SYSTEM_PROMPT.encode())
    stage = _snapshot_stage(snapshot, request.judge_calls, prompt_digest)
    maximum = stage.judge_max_usd
    if request.max_usd < maximum or request.task_cap < stage.judge_calls:
        raise ValueError('Approved cost and call limits must cover the judge-only plan')
    run = RunPlan(inputs=[_candidate_input(case) for case in cases], benchmark_v5_sha256=snapshot.digest,
        protected_rsi_graph=request.protected_rsi_graph, kind='live_experiment', execution_mode='live',
        task_id=read_task(root)['task_id'], task_call_cap=request.task_cap, max_calls=stage.judge_calls,
        evidence_stage=stage)
    donors = (_donor_commitments(root, request, owner_reference) if recovery is None
              else {recovery.source_run: recovery.source_assessment})
    return EvaluationPlan(request=request, run=run, maximum_usd=maximum, judge_prompt_digest=prompt_digest,
                          donor_commitments=donors)


def _snapshot_stage(snapshot: Snapshot, judge_calls: int, prompt_digest: str) -> EvidenceStage:
    return EvidenceStage(reference_kind='snapshot', scorer=PAIR_EVIDENCE_CONTRACT,
        reliability_policy=RELIABILITY_POLICY, settings=SETTINGS, pricing=JUDGE_PRICING,
        reference_sha256=snapshot.digest, prompt_sha256=prompt_digest, judge_calls=judge_calls,
        agent_peak_pricing=AGENT_PEAK_PRICING)


def _resolve_upstream(root: Path, request: EvaluationRequest, inputs: list[ResearchInput],
                      design: AgentDesign, task_id: str, owner_reference: str | None
                      ) -> DiscoveryOrigin | ReflectionOrigin | None:
    if request.upstream_run_id is None:
        return None
    path = private_root(root) / request.upstream_run_id
    if path.is_symlink() or any(item.is_symlink() for item in path.rglob('*')):
        raise ValueError('Parallel Discovery origin cannot contain symlinks')
    if not (path / 'v5-owner.json').is_file():
        raise ValueError('Retained review requires a native v5 Parallel Discovery Run')
    _require_run_owner(path, owner_reference)
    parent = Bundle.open(path)
    if (not isinstance(parent.plan, RunPlan) or not parent.plan.is_parallel_discovery
            or parent.plan.benchmark_v5_sha256 != request.snapshot or parent.plan.inputs != inputs
            or parent.plan.execution_mode != request.execution_mode or parent.plan.task_id != task_id):
        raise ValueError('Retained review requires live Parallel Discovery on the same v5 snapshot, Sources and task')
    validate_environment(parent)
    verify_native_binding(parent, owner_reference=owner_reference)
    return load_upstream(parent, design)


def _donor_commitments(root: Path, request: EvaluationRequest, owner_reference: str | None) -> dict[str, str]:
    commitments = {}
    if len(set(request.reuse_from)) != len(request.reuse_from):
        raise ValueError('Select distinct reuse Runs')
    for identity in request.reuse_from:
        directory = private_root(root) / identity
        _require_run_owner(directory, owner_reference)
        donor = Bundle.open(directory)
        if not isinstance(donor.plan, RunPlan) or donor.plan.benchmark_v5_sha256 != request.snapshot:
            raise ValueError('Judgment reuse requires the exact frozen v5 snapshot')
        if request.rsi_pair is not None:
            assert request.protected_rsi_graph is not None
            treatment = read_rsi_publication(root, request.protected_rsi_graph)
            origin = (read_rsi_publication(root, donor.plan.protected_rsi_graph)
                      if donor.plan.protected_rsi_graph is not None else None)
            if origin is None or origin.live is None or treatment.live is None or origin.live.grant != treatment.live.grant:
                raise ValueError('Live fixed judgments can only reuse exact packets from the current study grant')
        if (directory / 'v5-stop.json').exists() or (directory / 'v5-cancel.json').exists():
            raise ValueError('Judgment reuse requires a settled donor assessment')
        donor_path = assessment_directory(root.resolve(), identity)
        saved, digest, _ = open_plan(donor_path)
        if saved.inputs.evidence_quality.scope_sha256 != request.snapshot:
            raise ValueError('Donor assessment differs from its v5 snapshot')
        donor_report = canonical_report(donor_path)
        if (donor_report['state'] not in ('complete', 'complete_with_failures')
                or donor_report.get('campaign_stop')):
            raise ValueError('Judgment reuse requires a settled donor assessment')
        commitments[identity] = digest
    return commitments


def submit_evaluation(root: Path, plan: EvaluationPlan, *, request_key: str,
                      comparison: str | None = None, authority: LiveAuthority | None = None,
                      owner_reference: str | None = None) -> str:
    root = private_root(root)
    if preflight_evaluation(root, plan.request, owner_reference=owner_reference) != plan:
        raise ValueError('Evaluation plan differs from the verified snapshot or design')
    live = plan.request.execution_mode == 'live'
    if live and (authority is None or authority.plan_digest != plan.digest
                 or authority.task_cap != plan.request.task_cap or not authority.approval_reference.strip()):
        raise ValueError('Live evaluation requires explicit authority for the exact resolved plan')
    if not live and authority:
        raise ValueError('Recorded execution cannot receive paid authorization')
    ledger = Path(read_task(root)['ledger']) if live else None
    if plan.run.protected_rsi_graph is not None and ledger is not None:
        _require_rsi_fixture_task(ledger, root, plan, request_key)
    if comparison:
        from .comparison import verify_comparison_candidate
        verify_comparison_candidate(root, comparison, plan, owner_reference=owner_reference)
    identity = value_digest(['pcg-v5-run', TypeAdapter(Key).validate_python(request_key)])[:32]
    with locked(root / '.v5-snapshot.lock'), locked(root / '.v5-run.lock'):
        directory = root / identity
        if directory.exists():
            if Bundle.open(directory).plan != plan.run:
                raise ValueError('The request key already binds another Run plan')
        else:
            require_unexposed_snapshot(root, inspect_snapshot(root, plan.request.snapshot, owner_reference=owner_reference))
            if authority:
                funds_for(root)
            Bundle.create(directory, plan.run, task_ledger=ledger)
        put_record(directory / 'v5-binding.json', plan.model_dump(mode='json'))
        put_record(directory / 'v5-owner.json', {'reference': owner_reference})
        publication = (read_rsi_publication(root, plan.run.protected_rsi_graph)
                       if plan.run.protected_rsi_graph else None)
        if publication is not None and publication.live is not None:
            if plan.request.rsi_pair is not None and comparison is None:
                raise ValueError('The live treatment requires its verified paired comparison')
            put_record(directory / 'v5-rsi-capacity.json', {'request_key': request_key})
        if authority:
            _authorize_native(Bundle.open(directory), authority)
        put_record(directory / 'v5-comparison.json', {'comparison': comparison})
    return identity


class EvaluationState(TypedDict, total=False):
    native: dict
    report: dict


def continue_evaluation(root: Path, identity: str, provider: Provider | None = None, judge: Judge | None = None,
                        *, owner_reference: str | None = None, api_key: str = '',
                        max_new_graph_attempts: int | None = None,
                        parent_should_stop: Callable[[], bool] | None = None,
                        judge_client: httpx.Client | None = None) -> EvaluationResult:
    if max_new_graph_attempts is not None and max_new_graph_attempts < 0:
        raise ValueError('Continuation checkpoint must be nonnegative')
    bundle, plan, snapshot = _open_verified(root, identity, owner_reference=owner_reference)
    if plan.run.protected_rsi_graph is not None:
        if provider is not None:
            raise ValueError('Protected RSI Evaluation accepts only a substituted judge or an authorized live judge')
        publication = read_rsi_publication(root, plan.run.protected_rsi_graph)
        if publication.live is not None and judge is not None:
            raise ValueError('A substituted judge cannot establish a live protected result')
        if api_key:
            require_live_rsi_judge(bundle)
    custody = (locked(root / '.v5-untouched-execution.lock')
               if snapshot.selection.purpose == 'untouched' else nullcontext())
    with custody, locked(bundle.path / '.v5-evaluation.lock'):
        path = bundle.path / 'v5-report.json'
        if path.exists() or (bundle.path / 'v5-stop.json').exists():
            return verify_evaluation(root, identity, owner_reference=owner_reference)
        require_unexposed_snapshot(root, snapshot)
        live = plan.request.execution_mode == 'live'
        if live:
            funds_for(root)
            bundle.authorization_id = 'v5-authorized'
            recover_reservations(bundle)
        start_path = bundle.path / 'v5-start.json'
        if not start_path.exists():
            put_record(start_path, {'started': time()})
        deadline = read_record(start_path)['started'] + plan.request.seconds

        def stop():
            return (time() >= deadline or (bundle.path / 'v5-cancel.json').exists()
                    or (parent_should_stop is not None and parent_should_stop()))

        def check_funding_dispatch() -> None:
            if stop():
                raise BudgetExceeded('Evaluation stopped before the provider dispatch')

        bundle.check_funding_dispatch = check_funding_dispatch
        graph = StateGraph(EvaluationState)
        graph.add_node('native', lambda _: {'native': _execute_graphs(
            bundle, provider, live=live, should_stop=stop, owner_reference=owner_reference,
            max_new_graph_attempts=max_new_graph_attempts)})
        graph.add_node('assess', lambda state: {'report': _assess(
            root, bundle, plan, snapshot, judge=judge, api_key=api_key, should_stop=stop,
            deadline=deadline, native_stop=state['native']['stop_reason'], judge_client=judge_client).model_dump(mode='json')})
        graph.add_edge(START, 'native')
        graph.add_edge('native', 'assess')
        graph.add_edge('assess', END)
        report = graph.compile().invoke({})['report']
        result = EvaluationResult.model_validate(report)
        if result.state == 'cancelled' or result.execution_stop or (
                result.state == 'complete' and result.evidence_state != 'pending'):
            put_record(path, report)
        return result


def _execute_graphs(bundle: Bundle, provider: Provider | None, *, live: bool, should_stop: Callable[[], bool],
                    owner_reference: str | None, max_new_graph_attempts: int | None) -> dict:
    assert isinstance(bundle.plan, RunPlan)
    if bundle.plan.protected_rsi_graph is not None:
        return {'stop_reason': 'matrix_complete'}
    if provider is None:
        raise ValueError('The native graph stage requires its configured provider')
    return execute(bundle, provider=provider, live=live, should_stop=should_stop, v5_owner_reference=owner_reference,
                   max_new_attempts=max_new_graph_attempts)


def evaluation_result(root: Path, identity: str, *, owner_reference: str | None = None) -> EvaluationResult:
    return verify_evaluation(root, identity, owner_reference=owner_reference)


def evaluation_status(root: Path, identity: str, *, owner_reference: str | None = None) -> dict:
    bundle, plan, _ = _open_verified(root, identity, owner_reference=owner_reference)
    report = bundle.path / 'v5-report.json'
    if report.exists() or (bundle.path / 'v5-start.json').exists():
        return verify_evaluation(root, identity, owner_reference=owner_reference).model_dump(mode='json')
    return {'run_id': identity, 'state': 'cancelling' if (bundle.path / 'v5-cancel.json').exists() else 'pending',
            'completed_graphs': len(plan.run.inputs) if plan.run.protected_rsi_graph else len(bundle.results()),
            'planned_graphs': len(plan.run.inputs),
            'attempts': bundle.attempt_count, 'maximum_usd': str(plan.maximum_usd)}


def cancel_evaluation(root: Path, identity: str, *, owner_reference: str | None = None) -> None:
    bundle, _, _ = _open_verified(root, identity, owner_reference=owner_reference)
    if not (bundle.path / 'v5-report.json').exists():
        put_record(bundle.path / 'v5-cancel.json', {'run_id': identity})


def verify_evaluation(root: Path, identity: str, *, owner_reference: str | None = None) -> EvaluationResult:
    bundle, _, snapshot = _open_verified(root, identity, owner_reference=owner_reference)
    inputs, cases, origin = _verified_graphs(root, bundle, snapshot)
    result = _report(root, bundle, snapshot, inputs, cases, origin)
    retained = bundle.path / 'v5-report.json'
    if retained.exists() and result.model_dump(mode='json') != read_record(retained):
        raise ValueError('Evaluation differs from provider-free replay')
    return EvaluationResult.model_validate_json(result.model_dump_json())


def _open_verified(root: Path, identity: str, *, owner_reference: str | None = None):
    directory = private_root(root) / TypeAdapter(Key).validate_python(identity)
    _require_run_owner(directory, owner_reference)
    bundle = Bundle.open(directory)
    validate_environment(bundle)
    plan, snapshot, _ = verify_native_binding(bundle, owner_reference=owner_reference)
    if plan.run.protected_rsi_graph is not None:
        read_run_authorization(bundle, 'v5-authorized')
    return bundle, plan, snapshot


def _require_run_owner(directory: Path, owner_reference: str | None) -> str | None:
    binding = read_record(directory / 'v5-owner.json')['reference']
    if binding and owner_reference != binding:
        raise ValueError('Untouched Run requires its retained owner authority')
    return binding


def verify_native_binding(bundle: Bundle, *, owner_reference: str | None = None):
    root = bundle.path.parent
    binding = _require_run_owner(bundle.path, owner_reference)
    plan = EvaluationPlan.model_validate(read_record(bundle.path / 'v5-binding.json'))
    if (plan.request.execution_mode == 'live'
            and read_record(bundle.path / 'execution-binding.json')['v5_plan_digest'] != plan.digest):
        raise ValueError('Evaluation plan differs from its retained authorization')
    snapshot = verify_snapshot(root, plan.request.snapshot, owner_reference=binding)
    expected, origin = _resolve_plan(root, plan.request, binding)
    if bundle.plan != plan.run or expected != plan:
        raise ValueError('Native Run differs from its v5 evaluation binding')
    return plan, snapshot, origin


def _authorize_native(bundle: Bundle, authority: LiveAuthority) -> None:
    invocation = 'v5-authorized'
    identity = f'{bundle.path.name}-{invocation}'
    put_record(bundle.path / 'execution-binding.json', {'v5_plan_digest': authority.plan_digest})
    ledger = bundle.task_ledger
    with task_lock(ledger):
        assert isinstance(bundle.plan, RunPlan)
        # submit_evaluation already binds protected fixtures to the exact study hold.
        task = task_state(ledger)
        shared = ledger / 'authorizations' / f'{identity}.json'
        if not shared.exists() and task['used'] + bundle.plan.max_calls > authority.task_cap:
            raise ValueError('Shared allowance cannot cover the approved Run')
        record = {'authorization': identity, 'invocation': invocation, 'task_id': task['task_id'],
                  'task_cap': authority.task_cap, 'invocation_cap': bundle.plan.max_calls,
                  'plan_digest': native_digest(bundle), 'bundle_path': str(bundle.path.resolve()),
                  'approval_reference': authority.approval_reference, **benchmark_stage_grant(bundle.plan)}
        put_record(shared, record)
        put_record(bundle.path / 'authorizations' / f'{invocation}.json', record)


def _require_rsi_fixture_task(ledger: Path, root: Path, plan: EvaluationPlan, request_key: str) -> None:
    directory = ledger / 'coordinator'
    grant_path = directory / 'grant.json'
    assert plan.run.protected_rsi_graph is not None
    publication = read_rsi_publication(root, plan.run.protected_rsi_graph)
    if not grant_path.exists():
        if publication.live is not None:
            raise ValueError('Live protected RSI requires the Coordinator grant')
        return
    grant = read_record(grant_path)
    policy = grant['plan']['spec'].get('rsi_study')
    allowed_fixture = (policy and policy.get('fixture') is True and publication.live is None
                       and protected_pair(root, publication) is not None)
    live = policy.get('live') if policy else None
    allowed_live = (live and publication.live is not None and publication.live.grant == grant['digest']
                    and plan.request.judge_calls == live['judge_calls_per_architecture']
                    and plan.request.seconds == live['evaluation_seconds']
                    and request_key == value_digest([
                        grant['digest'], 'fixed-semantic', publication.live.runtime.candidate])[:32])
    hold = directory / 'capacity' / f'{TypeAdapter(Key).validate_python(request_key)}.json'
    retained = read_record(hold) if hold.exists() else {}
    if (not (allowed_fixture or allowed_live)
            or retained.get('kind') != 'evaluation' or retained.get('grant') != grant['digest']
            or retained.get('digest') != plan.digest
            or retained.get('bound', {}).get('attempts') != plan.run.max_calls
            or Decimal(retained.get('bound', {}).get('usd', '-1')) != plan.maximum_usd):
        raise ValueError('Unbound protected RSI judges cannot spend Coordinator capacity; use the exact evaluation hold')


def require_live_rsi_judge(bundle: Bundle) -> None:
    """Allow credentials only for a live protected graph and its retained judge-only hold."""
    root = bundle.path.parent
    plan, _, _ = verify_native_binding(bundle)
    assert plan.run.protected_rsi_graph is not None
    publication = read_rsi_publication(root, plan.run.protected_rsi_graph)
    binding = bundle.path / 'v5-rsi-capacity.json'
    if publication.retained_baseline is not None:
        raise ValueError('The retained comparator has no paid judge authority')
    if publication.live is None or not binding.exists():
        raise ValueError('Protected RSI Evaluation accepts only a substituted judge')
    request_key = read_record(binding)['request_key']
    expected = value_digest(['pcg-v5-run', request_key])[:32]
    if expected != bundle.path.name:
        raise ValueError('Live protected Evaluation differs from its retained request key')
    _require_rsi_fixture_task(bundle.task_ledger, root, plan, request_key)
    from private_client_graph.research.coordinator.authority import open_grant, require_open_rsi_dispatch

    owner, _ = open_grant(root)
    policy = owner.spec.rsi_study
    if policy and policy.live and publication.baseline_recovery and publication.baseline_recovery.settled:
        if policy.live.confirmed_execution:
            raise ValueError('The confirmed experiment comparator replay has no paid judge authority')
        if policy.live.campaign and policy.live.campaign.continuation:
            raise ValueError('The retained campaign comparator replay has no paid judge authority')
    require_open_rsi_dispatch(root)


def run_authorized_evaluation(root: Path, identity: str, api_key: str, *,
                              owner_reference: str | None = None,
                              max_new_graph_attempts: int | None = None) -> EvaluationResult:
    _, plan, _ = _open_verified(root, identity, owner_reference=owner_reference)
    if plan.request.execution_mode != 'live' or not api_key:
        raise ValueError('Authorized live Run and DeepSeek credentials are required')
    if plan.run.protected_rsi_graph is not None:
        return continue_evaluation(root, identity, owner_reference=owner_reference, api_key=api_key,
                                   max_new_graph_attempts=max_new_graph_attempts)

    provider = partial(invoke_deepseek, api_key=api_key, max_output_tokens=AGENT_OUTPUT_LIMIT)
    return continue_evaluation(root, identity, provider, owner_reference=owner_reference, api_key=api_key,
                               max_new_graph_attempts=max_new_graph_attempts)


def _retained_design(design: AgentDesign) -> bool:
    return (design.label.id, design.label.version) in ((HYBRID_RECONCILIATION, 1), (PARALLEL_DISCOVERY_REFLECTOR, 2))


def _supported(design: AgentDesign) -> bool:
    return (design.input_mode == 'fresh' and design.resolver == 'none') or _retained_design(design)


def _candidate_input(case: Admission | FixedDevelopmentCase) -> ResearchInput:
    return ResearchInput(sample_id=f'v5_{case.case_id}', case_id=case.case_id, cohort='authored',
                         source=case.reference.sources[0].text, sources=list(case.reference.sources),
                         truth=GroundTruth(entities=[], relationships=[]),
                         extraction=ExtractionResult(relationships=[]))


def _assess(root: Path, bundle: Bundle, plan: EvaluationPlan, snapshot: Snapshot, *,
            judge: Judge | None, api_key: str, should_stop: Callable[[], bool], deadline: float,
            native_stop: str, judge_client: httpx.Client | None) -> EvaluationResult:
    inputs, cases, origin = _verified_graphs(root, bundle, snapshot)
    if (native_stop == 'matrix_complete' and plan.run.is_parallel_discovery
            and plan.request.execution_mode == 'live' and all(row['outcome'] != 'unattempted' for row in cases)):
        seal_parallel_parent(bundle)
    stage = plan.run.evidence_stage
    directory = assessment_directory(root.resolve(), bundle.path.name)
    if native_stop not in ('matrix_complete', REQUESTED_CHECKPOINT) and not should_stop():
        put_record(bundle.path / 'v5-stop.json', {'reason': native_stop})
    if (native_stop == 'matrix_complete' and stage and not should_stop()
            and all(case['outcome'] != 'unattempted' for case in cases)):
        if not directory.exists():
            directory.parent.mkdir(mode=0o700, exist_ok=True)
            donors = tuple(assessment_directory(root.resolve(), identity) for identity in plan.request.reuse_from)
            recovery = _baseline_recovery(bundle)
            if recovery is not None:
                donors = (assessment_directory(recovery.source_root, recovery.source_run),)
            freeze(directory, inputs, task_root=root, task_call_ceiling=plan.request.task_cap,
                   pricing=stage.pricing, max_usd=stage.judge_max_usd, run=bundle, donors=donors,
                   carry_settled_failures=recovery is not None and recovery.settled)
        retained, _, _ = open_plan(directory)
        _verify_recovered_assessment(bundle, directory)
        if judge is not None or api_key or not retained.payable:
            try:
                execute_for_run(bundle, directory, api_key=api_key, should_stop=should_stop,
                                snapshot_inputs=inputs, judge=judge, http_client=judge_client)
            except (AssessmentStopped, BudgetExceeded) as error:
                put_record(bundle.path / 'v5-stop.json', {'reason': str(error)})
    if time() >= deadline and not (bundle.path / 'v5-stop.json').exists():
        put_record(bundle.path / 'v5-stop.json', {'reason': 'Evaluation execution deadline reached'})
    return _report(root, bundle, snapshot, inputs, cases, origin)


def _verified_graphs(root: Path, bundle: Bundle, snapshot: Snapshot
                     ) -> tuple[AssessmentInputs, list[dict[str, Any]], DiscoveryOrigin | ReflectionOrigin | None]:
    plan = bundle.plan
    assert isinstance(plan, RunPlan)
    if not assessment_directory(root, bundle.path.name).exists():
        attempts, reasons = retained_run_attempts(bundle, include_evidence=True)
        if reasons or any(row['request'].get('stage') == 'evidence_equivalence' for row in attempts):
            raise ValueError('Retained Evidence reservations require their original assessment plan')
    admitted = load_cases(root, snapshot)
    protected = (load_rsi_graph_observations(root, plan.protected_rsi_graph, snapshot, admitted)
                 if plan.protected_rsi_graph is not None else None)
    origin = _origin_for_retained_run(bundle)
    if protected is not None:
        if bundle.results():
            raise ValueError('Protected RSI Evaluation cannot contain native graph results')
        results = {}
    elif isinstance(origin, ReflectionOrigin):
        results = verify_retained_review(bundle, lambda slot, attempt: build_reflection_result(
            plan, origin, slot, attempt))
    elif isinstance(origin, DiscoveryOrigin):
        results = verify_retained_review(bundle, lambda slot, attempt: build_reconciliation_result(
            plan, origin, slot, attempt))
    elif plan.is_parallel_discovery and (bundle.path / 'v5-discovery.json').exists():
        results, _ = verify_parallel_publication(bundle)
    else:
        results = {row['sample_id']: ResearchResult.model_validate(row) for row in bundle.results()}
    cases = []
    items: list[Item] = []
    for case, slot, template in zip(admitted, plan.planned_slots, plan.inputs, strict=True):
        result = results.get(slot.sample_id)
        state: CanonicalState | None
        failure: str | None
        if protected is not None:
            state, delivery = protected[case.case_id]
            failure = None if state is not None else delivery
        elif origin is not None:
            state = result.state if result is not None else None
            failure = result.status if result is not None and state is None else None
        elif slot.worker_attempt_ids:
            state, failure = _verify_workers(bundle, template, slot, result)
        else:
            attempt_id = slot.extraction_attempt_id
            if attempt_id is None:
                raise ValueError('Native extraction slot is missing its committed attempt identity')
            attempt = bundle.attempt(attempt_id)
            state = _verify_candidate(case, result, attempt, plan)
            failure = (attempt or {}).get('status') if state is None else None
        actual = _attached_evidence(state) if state is not None else {}
        expected = set(case.reference.graph_edges)
        items.extend(assessment_items(case, actual, has_graph=state is not None))
        row = {'case_id': case.case_id, 'tp': len(expected & actual.keys()),
               'fp': sorted(actual.keys() - expected), 'fn': sorted(expected - actual.keys()),
               'outcome': ('scored' if state is not None else
                                  (failure if protected is not None else result.status if result else 'unattempted')),
               'operational_failure': failure}
        if isinstance(case, Admission):
            row.update(reviewer_families=[seat.route.family for seat in case.qualification.seats],
                       adjudicator_family=case.qualification.adjudicator.family)
        cases.append(row)
    return assessment_inputs(bundle, snapshot, cases, items), cases, origin


def replay_bound_evaluation(bundle: Bundle, snapshot: Snapshot) -> EvaluationResult:
    """Recompute a separately verified source binding under the canonical scoring contract."""
    root = bundle.path.parent
    inputs, cases, origin = _verified_graphs(root, bundle, snapshot)
    return _report(root, bundle, snapshot, inputs, cases, origin)


def _origin_for_retained_run(bundle: Bundle) -> DiscoveryOrigin | ReflectionOrigin | None:
    if not isinstance(bundle.plan, RunPlan) or bundle.plan.retained_discovery_lineage is None:
        return None
    owner = read_record(bundle.path / 'v5-owner.json')['reference']
    _, _, origin = verify_native_binding(bundle, owner_reference=owner)
    return origin


def _baseline_recovery(bundle: Bundle) -> BaselineRecovery | None:
    assert isinstance(bundle.plan, RunPlan)
    publication = bundle.plan.protected_rsi_graph
    if publication is None:
        return None
    return read_rsi_publication(bundle.path.parent, publication).baseline_recovery


def _verify_recovered_assessment(bundle: Bundle, directory: Path) -> None:
    recovery = _baseline_recovery(bundle)
    if recovery is None:
        return
    plan, _, _ = open_plan(directory)
    donor = assessment_directory(recovery.source_root, recovery.source_run)
    if (len(plan.carried_failures) != recovery.carried_judgments
            or len(plan.reused) != recovery.reused_judgments or len(plan.payable) != recovery.payable_judgments
            or (not recovery.settled and any(
                (sealed.origin_run, sealed.origin_plan_sha256) != (recovery.source_run, recovery.source_assessment)
                for sealed in plan.reused.values()))):
        raise JournalIntegrityError('Baseline Evidence recovery differs from the committed judgments and remaining work')
    try:
        verify_judgment_donor(plan, donor, carry_settled_failures=recovery.settled)
    except (OSError, ValueError, KeyError) as error:
        raise JournalIntegrityError('Baseline Evidence recovery differs from the original sealed judgments') from error


def _report(root: Path, bundle: Bundle, snapshot: Snapshot, inputs: AssessmentInputs, cases: list[dict[str, Any]],
            origin: DiscoveryOrigin | ReflectionOrigin | None) -> EvaluationResult:
    assert isinstance(bundle.plan, RunPlan)
    identity = bundle.path.name
    directory = assessment_directory(root, identity)
    if directory.exists():
        _verify_recovered_assessment(bundle, directory)
    assessment = assessment_report(directory, inputs)
    targets: dict[str, list[dict[str, Any]]] = {}
    for target in assessment['targets']:
        targets.setdefault(target['condition'], []).append({
            'target_id': target['id'], 'edge': target['edge'], 'state': target['status'],
            'coverage_bounds': target['coverage_bounds'], 'multi_source': target['multi_source_qualification'],
        })
    for case in cases:
        case['proofs'] = targets.get(case['case_id'], [])
    bounds = assessment['score_bounds']

    def level(metric: str) -> float | None:
        bound = bounds[metric]
        return bound['lower'] if bound['determinate'] else None

    adjusted = assessment['evidence_adjusted_f1'] or {}
    graph = inputs.evidence_quality.qualified_graph
    assert graph is not None and inputs.population is not None
    stop_path = bundle.path / 'v5-stop.json'
    stop = read_record(stop_path)['reason'] if stop_path.exists() else assessment.get('campaign_stop')
    graph_state: Literal['complete', 'partial'] = (
        'partial' if any(row['outcome'] == 'unattempted' for row in cases) else 'complete')
    run_state: Literal['complete', 'cancelled', 'partial'] = (
        'cancelled' if (bundle.path / 'v5-cancel.json').exists() else
        'partial' if stop or graph_state == 'partial' else 'complete')
    evidence_state = assessment['state']
    if bundle.plan.evidence_stage and not assessment['plan_sha256'] and not stop and run_state != 'cancelled':
        evidence_state = 'pending'
    methodology: Literal['consensus_adjudication', 'original_qualification'] = (
        'original_qualification' if snapshot.selection.v4_development else 'consensus_adjudication')
    return EvaluationResult(run_id=identity, snapshot=inputs.evidence_quality.scope_sha256, state=run_state,
        graph_state=graph_state,
        graph_f1=graph.f1, evidence_adjusted_f1=level('evidence_adjusted_f1'), evidence_support=level('evidence_support'),
        proof_completion=level('proof_completion'), multi_source_coverage=level('multi_source_coverage'),
        true_positive=graph.counts.tp, false_positive=graph.counts.fp, false_negative=graph.counts.fn,
        annotation_numerator=inputs.population.formal_targets, annotation_denominator=inputs.population.expected_relationships,
        incomplete_recovered=adjusted.get('incomplete_recovered_proofs', 0), evidence_state=evidence_state,
        assessment=assessment, execution_stop=stop, reference_methodology=methodology, cases=tuple(cases),
        operations=_operations(bundle, assessment, origin))


def _operations(bundle: Bundle, assessment: dict[str, Any],
                origin: DiscoveryOrigin | ReflectionOrigin | None) -> dict[str, Any]:
    assert isinstance(bundle.plan, RunPlan)
    attempts, reasons = retained_run_attempts(bundle, include_evidence=True)
    if reasons:
        raise ValueError('Retained attempt authority could not be verified')
    if bundle.plan.execution_mode == 'live':
        authority = read_run_authorization(bundle, 'v5-authorized')
        for row in attempts:
            attempt_id = row['attempt_id']
            path = bundle.task_ledger / 'reservations' / f'{bundle.manifest["experiment_id"]}-{attempt_id}.json'
            reservation = read_record(path)
            if (reservation != {key: row.get(key) if key != 'status' else 'uncertain' for key in reservation}
                    or reservation['authorization'] != authority['authorization']):
                raise ValueError('Retained native attempt differs from the authorized reservation')
    inherited = [_account_attempt(row) for row in origin.attempts] if origin else []
    accounting = [_account_attempt(row) for row in attempts if row['request'].get('stage') != 'evidence_equivalence']
    protected_graph = bundle.plan.protected_rsi_graph
    publication = read_rsi_publication(bundle.path.parent, protected_graph) if protected_graph else None
    judge_transport = 'live' if publication is not None and publication.live is not None else 'substituted'
    if protected_graph is not None and accounting:
        raise ValueError('Protected RSI Evaluation cannot contain native graph attempts')
    evidence = assessment['operations'] or {}
    graph_known = sum(row['estimated_usd'] or 0 for row in accounting)
    graph_unknown = sum(row['estimated_usd'] is None for row in accounting)
    inherited_known = sum(row['estimated_usd'] or 0 for row in inherited)
    inherited_unknown = sum(row['estimated_usd'] is None for row in inherited)
    evidence_known = evidence.get('known_estimated_peak_usd') or 0
    evidence_unknown = evidence.get('reserved_attempts_without_usage', 0)
    return {
        **({'protected_rsi_graph': protected_graph, 'judgment_transport': judge_transport} if protected_graph else {}),
        'attempts': len(attempts), 'graph_attempts': len(accounting), 'graph_receipts': accounting,
        'upstream_run_id': origin.lineage.run_id if origin else None,
        'inherited_graph_attempts': len(inherited), 'architecture_graph_attempts': len(accounting) + len(inherited),
        'known_inherited_graph_usd': inherited_known, 'inherited_unpriced_attempts': inherited_unknown,
        'known_architecture_usd': graph_known + inherited_known,
        'architecture_usd': graph_known + inherited_known if not (graph_unknown or inherited_unknown) else None,
        'known_evaluation_usd_including_upstream': graph_known + inherited_known + evidence_known,
        'evaluation_usd_including_upstream': (graph_known + inherited_known + evidence_known
                                              if not (graph_unknown or inherited_unknown or evidence_unknown) else None),
        'known_graph_usd': graph_known, 'known_incremental_evidence_usd': evidence_known,
        'known_total_usd': graph_known + evidence_known,
        'known_incremental_evaluation_usd': graph_known + evidence_known,
        'incremental_evaluation_usd': (graph_known + evidence_known
                                       if not (graph_unknown or evidence_unknown) else None),
        'estimated_usd': graph_known + evidence_known if not (graph_unknown or evidence_unknown) else None,
        'unpriced_attempts': graph_unknown + evidence_unknown, 'evidence': evidence,
    }


def _account_attempt(row):
    response = row.get('response') or {}
    usage = TokenUsage.model_validate(response['usage']) if response.get('usage') else None
    return {'id': row['attempt_id'], 'status': row['status'],
            'stage': row['request'].get('stage'), 'model': response.get('returned_model'),
            'usage': usage.model_dump(mode='json') if usage else None,
            'latency_seconds': row.get('provider_seconds'),
            'estimated_usd': estimate_cost(usage, AGENT_PEAK_PRICING) if usage else None}


def _verify_workers(bundle, template, slot, result):
    attempts = {role: receipt for role, identity in slot.worker_attempt_ids.items()
                if (receipt := bundle.attempt(identity)) is not None}
    for role, receipt in attempts.items():
        if receipt['request'] != worker_request(role, template, bundle.plan.settings).model_dump(mode='json'):
            raise ValueError('Discovery worker request differs from the frozen Sources')
    if result is None:
        return None, None
    expected = build_parallel_result(template, slot, attempts, pricing=bundle.plan.pricing)
    if result.state != expected.state or result.sourced_extraction != expected.sourced_extraction:
        raise ValueError('Published Discovery graph differs from the native worker receipts')
    return expected.state, expected.status if expected.state is None else None


def _verify_candidate(case, result, attempt, plan):
    if attempt is not None:
        expected_request = ModelRequest(stage='extraction', source=case.reference.sources[0].text,
                                        sources=list(case.reference.sources), settings=plan.settings,
                                        extractor_version=plan.extractor_version)
        if attempt['request'] != expected_request.model_dump(mode='json'):
            raise ValueError('Native extraction request differs from the frozen Sources and configuration')
    if result is None or result.state is None:
        return None
    if not attempt or attempt['status'] != 'completed':
        raise ValueError('Published graph lacks a completed native extraction receipt')
    retained = SourcedExtractionResult.model_validate(attempt['response']['payload'])
    expected = build_canonical_state(retained.relationships, sources=list(case.reference.sources))
    if retained != result.sourced_extraction or expected != result.state:
        raise ValueError('Published graph differs from its native extraction receipt')
    return expected

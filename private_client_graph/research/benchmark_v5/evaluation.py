"""Frozen v5 binding to the native Run and retained evidence verification."""
from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from functools import partial
from time import perf_counter
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field, TypeAdapter

from benchmark_v3.replay_evidence import _attached_evidence
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import ExtractionResult, GroundTruth, SourcedExtractionResult
from private_client_graph.research.agent_designs import agent_design_catalogue, get_agent_design
from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.evidence_stage import (
    AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, AGENT_PEAK_PRICING, JUDGE_INPUT_LIMIT,
    JUDGE_MODEL, JUDGE_OUTPUT_LIMIT, JUDGE_PRICING, _maximum,
)
from private_client_graph.research.inputs import ResearchInput
from private_client_graph.research.live_accounting import (
    plan_digest as native_digest, read_run_authorization, read_task, recover_reservations, task_lock, task_state,
)
from private_client_graph.research.provider import (
    ModelRequest, ModelResponse, ModelSettings, invoke_deepseek, invoke_deepseek_json,
)
from private_client_graph.research.results import ResearchResult
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.runner import Provider, execute, validate_environment
from private_client_graph.research.semantic_evidence.judging import (
    JudgePacket, Quotation, SYSTEM_PROMPT, exact_matches, make_packet, parse_judgment,
)
from private_client_graph.research.semantic_evidence.packet_wire import compact_packet_json
from private_client_graph.research.semantic_evidence.source_context import quotation_occurrences

from .contracts import Admission, Contract, Key
from .snapshot import Snapshot, inspect_snapshot, load_cases, verify_snapshot
from .storage import LiveAuthority, locked, private_root, put_record, read_record


class EvaluationRequest(Contract):
    snapshot: str = Field(pattern=r'^[0-9a-f]{64}$')
    design: str = 'extractor-v1'
    design_version: int = 1
    settings: ModelSettings | None = None
    execution_mode: Literal['recorded', 'live'] = 'recorded'
    max_usd: Decimal = Field(default=Decimal(0), ge=0)
    task_cap: int = Field(default=0, ge=0)


class EvaluationPlan(Contract):
    request: EvaluationRequest
    run: RunPlan
    maximum_usd: Decimal
    judge_prompt_digest: str

    @property
    def digest(self):
        return value_digest(self.model_dump(mode='json'))


class EvaluationResult(Contract):
    run_id: Key
    snapshot: str
    state: Literal['complete', 'cancelled', 'partial']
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
    cases: tuple[dict[str, Any], ...]
    operations: dict[str, Any]


Judge = Callable[[JudgePacket], ModelResponse]


def discover_designs() -> list[dict]:
    rows = []
    for label in agent_design_catalogue():
        design = get_agent_design(label.id, version=label.version)
        rows.append({'design': label.model_dump(mode='json'), 'commitment': design.commit().model_dump(mode='json'),
                     'configuration_schema': ModelSettings.model_json_schema(),
                     'supported_on_v5': _supported(design), 'mutation_boundary': 'candidate graph only'})
    return rows


def preflight_evaluation(root: Path, request: EvaluationRequest, *, owner_reference: str | None = None) -> EvaluationPlan:
    snapshot = inspect_snapshot(root, request.snapshot, owner_reference=owner_reference)
    design = get_agent_design(request.design, version=request.design_version, selectable_only=True)
    if not _supported(design):
        raise ValueError('This v5 evaluator currently supports registered single-pass fresh-input designs')
    inputs = [_candidate_input(case) for case in load_cases(root, snapshot)]
    live = request.execution_mode == 'live'
    judge_calls = snapshot.weight.numerator
    maximum = (len(inputs) * _maximum(AGENT_PEAK_PRICING, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT)
               + judge_calls * _maximum(JUDGE_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT))
    if live and (request.max_usd < maximum or request.task_cap < len(inputs) + judge_calls):
        raise ValueError('Approved cost and call limits must cover the complete candidate and Evidence plan')
    if not live and (request.max_usd or request.task_cap):
        raise ValueError('Recorded execution does not require spending limits')
    run = RunPlan(inputs=inputs, benchmark_v5_sha256=snapshot.digest, agent_design=design.commit(),
                  settings=request.settings or design.default_settings(), extractor_version=design.extractor_version,
                  input_mode='fresh', execution_mode=request.execution_mode, fresh_extractions=1, repetitions=1,
                  kind='live_experiment' if live else 'demonstration',
                  task_id=read_task(root)['task_id'] if live else '91', task_call_cap=request.task_cap,
                  max_calls=len(inputs) + judge_calls, invocation_cap=len(inputs), v5_evidence_calls=judge_calls)
    return EvaluationPlan(request=request, run=run, maximum_usd=maximum,
                          judge_prompt_digest=checksum(SYSTEM_PROMPT.encode()))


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
    if comparison:
        from .comparison import verify_comparison_candidate
        verify_comparison_candidate(root, comparison, plan)
    identity = value_digest(['pcg-v5-run', TypeAdapter(Key).validate_python(request_key)])[:32]
    with locked(root / '.v5-run.lock'):
        directory = root / identity
        if directory.exists():
            if Bundle.open(directory).plan != plan.run:
                raise ValueError('The request key already binds another Run plan')
        else:
            Bundle.create(directory, plan.run, task_ledger=Path(read_task(root)['ledger']) if live else None)
        put_record(directory / 'v5-binding.json', plan.model_dump(mode='json'))
        put_record(directory / 'v5-owner.json', {'reference': owner_reference})
        if authority:
            _authorize_native(Bundle.open(directory), authority)
        put_record(directory / 'v5-comparison.json', {'comparison': comparison})
    return identity


class EvaluationState(TypedDict, total=False):
    native: dict
    report: dict


def continue_evaluation(root: Path, identity: str, provider: Provider, judge: Judge | None = None,
                        *, owner_reference: str | None = None) -> EvaluationResult:
    bundle, plan, snapshot = _open_verified(root, identity, owner_reference=owner_reference)
    with locked(bundle.path / '.v5-evaluation.lock'):
        path = bundle.path / 'v5-report.json'
        if path.exists():
            return verify_evaluation(root, identity, owner_reference=owner_reference)
        live = plan.request.execution_mode == 'live'
        if live:
            bundle.authorization_id = 'v5-authorized'
            recover_reservations(bundle)
        graph = StateGraph(EvaluationState)
        graph.add_node('native', lambda _: {'native': execute(
            bundle, provider=provider, live=live, should_stop=lambda: (bundle.path / 'v5-cancel.json').exists())})
        graph.add_node('verify', lambda _: {'report': _report(
            root, identity, bundle, snapshot, judge=judge).model_dump(mode='json')})
        graph.add_edge(START, 'native')
        graph.add_edge('native', 'verify')
        graph.add_edge('verify', END)
        report = graph.compile().invoke({})['report']
        put_record(path, report)
        return EvaluationResult.model_validate(report)


def evaluation_result(root: Path, identity: str, *, owner_reference: str | None = None) -> EvaluationResult:
    bundle, _, _ = _open_verified(root, identity, owner_reference=owner_reference)
    return EvaluationResult.model_validate(read_record(bundle.path / 'v5-report.json'))


def evaluation_status(root: Path, identity: str, *, owner_reference: str | None = None) -> dict:
    bundle, plan, _ = _open_verified(root, identity, owner_reference=owner_reference)
    report = bundle.path / 'v5-report.json'
    if report.exists():
        return read_record(report)
    return {'run_id': identity, 'state': 'cancelling' if (bundle.path / 'v5-cancel.json').exists() else 'pending',
            'completed_graphs': len(bundle.results()), 'planned_graphs': len(plan.run.inputs),
            'attempts': bundle.attempt_count, 'maximum_usd': str(plan.maximum_usd)}


def cancel_evaluation(root: Path, identity: str, *, owner_reference: str | None = None) -> None:
    bundle, _, _ = _open_verified(root, identity, owner_reference=owner_reference)
    if not (bundle.path / 'v5-report.json').exists():
        put_record(bundle.path / 'v5-cancel.json', {'run_id': identity})


def verify_evaluation(root: Path, identity: str, *, owner_reference: str | None = None) -> EvaluationResult:
    bundle, _, snapshot = _open_verified(root, identity, owner_reference=owner_reference)
    report = _report(root, identity, bundle, snapshot)
    if report.model_dump(mode='json') != read_record(bundle.path / 'v5-report.json'):
        raise ValueError('Evaluation differs from provider-free replay')
    return EvaluationResult.model_validate_json(report.model_dump_json())


def _open_verified(root: Path, identity: str, *, owner_reference: str | None = None):
    directory = private_root(root) / TypeAdapter(Key).validate_python(identity)
    bundle = Bundle.open(directory)
    validate_environment(bundle)
    plan, snapshot = verify_native_binding(bundle, owner_reference=owner_reference)
    return bundle, plan, snapshot


def verify_native_binding(bundle: Bundle, *, owner_reference: str | None = None):
    root = bundle.path.parent
    binding = read_record(bundle.path / 'v5-owner.json')['reference']
    if binding and owner_reference != binding and bundle.authorization_id != 'v5-authorized':
        raise ValueError('Untouched Run requires its retained owner authority')
    plan = EvaluationPlan.model_validate(read_record(bundle.path / 'v5-binding.json'))
    snapshot = verify_snapshot(root, plan.request.snapshot, owner_reference=binding)
    if bundle.plan != plan.run or preflight_evaluation(root, plan.request, owner_reference=binding) != plan:
        raise ValueError('Native Run differs from its v5 evaluation binding')
    return plan, snapshot


def _authorize_native(bundle: Bundle, authority: LiveAuthority) -> None:
    invocation = 'v5-authorized'
    identity = f'{bundle.path.name}-{invocation}'
    put_record(bundle.path / 'execution-binding.json', {'v5_plan_digest': authority.plan_digest})
    ledger = bundle.task_ledger
    with task_lock(ledger):
        task = task_state(ledger)
        shared = ledger / 'authorizations' / f'{identity}.json'
        if not shared.exists() and task['used'] + bundle.plan.max_calls > authority.task_cap:
            raise ValueError('Shared allowance cannot cover the approved Run')
        record = {'authorization': identity, 'invocation': invocation, 'task_id': task['task_id'],
                  'task_cap': authority.task_cap, 'invocation_cap': bundle.plan.max_calls,
                  'plan_digest': native_digest(bundle), 'bundle_path': str(bundle.path.resolve()),
                  'approval_reference': authority.approval_reference}
        put_record(shared, record)
        put_record(bundle.path / 'authorizations' / f'{invocation}.json', record)


def run_authorized_evaluation(root: Path, identity: str, api_key: str, *,
                              owner_reference: str | None = None) -> EvaluationResult:
    _, plan, _ = _open_verified(root, identity, owner_reference=owner_reference)
    if plan.request.execution_mode != 'live' or not api_key:
        raise ValueError('Authorized live Run and DeepSeek credentials are required')

    def judge(packet: JudgePacket) -> ModelResponse:
        body = compact_packet_json(packet)
        if len((SYSTEM_PROMPT + body).encode()) + 512 > JUDGE_INPUT_LIMIT:
            raise ValueError('Semantic Evidence packet exceeds its authorized input envelope')
        return invoke_deepseek_json(SYSTEM_PROMPT, body, settings=ModelSettings(model=JUDGE_MODEL),
                                    max_output_tokens=JUDGE_OUTPUT_LIMIT, api_key=api_key,
                                    base_url='https://api.deepseek.com/v1')

    provider = partial(invoke_deepseek, api_key=api_key, max_output_tokens=AGENT_OUTPUT_LIMIT)
    return continue_evaluation(root, identity, provider, judge, owner_reference=owner_reference)


def _supported(design):
    return design.input_mode == 'fresh' and design.resolver == 'none' and design.stages == ('extraction', 'canonical_graph')


def _candidate_input(case: Admission) -> ResearchInput:
    return ResearchInput(sample_id=f'v5_{case.case_id}', case_id=case.case_id, cohort='authored',
                         source=case.reference.sources[0].text, sources=list(case.reference.sources),
                         truth=GroundTruth(entities=[], relationships=[]),
                         extraction=ExtractionResult(relationships=[]))


def _report(root, identity, bundle, snapshot: Snapshot, *, judge=None) -> EvaluationResult:
    results = {row['sample_id']: ResearchResult.model_validate(row) for row in bundle.results()}
    cases = []
    support = completed = incomplete = 0
    joint = []
    exact_only = False
    judge_failures = 0
    for case, slot in zip(load_cases(root, snapshot), bundle.plan.planned_slots, strict=True):
        result = results.get(slot.sample_id)
        attempts = bundle.attempt(slot.extraction_attempt_id)
        state = _verify_candidate(case, result, attempts, bundle.plan)
        actual = _attached_evidence(state) if state is not None else {}
        expected = set(case.reference.graph_edges)
        proof_rows = []
        for target in case.reference.proofs:
            coverage, status, missing = _proof(bundle, case, target, actual.get(target.edge, set()), judge)
            support += coverage > 0
            completed += coverage == 1
            incomplete += target.edge in actual and coverage < 1
            exact_only |= status == 'exact_only'
            judge_failures += status == 'failed'
            if target.multi_source == 'qualified':
                joint.append(coverage)
            proof_rows.append({'edge': target.edge, 'coverage': float(coverage), 'state': status,
                               'missing_members': missing, 'multi_source': target.multi_source})
        cases.append({'case_id': case.case_id, 'tp': len(expected & actual.keys()),
                      'fp': sorted(actual.keys() - expected), 'fn': sorted(expected - actual.keys()),
                      'outcome': 'scored' if state is not None else (result.status if result else 'unattempted'),
                      'operational_failure': (attempts or {}).get('status') if state is None else None,
                      'proofs': proof_rows})
    tp = sum(row['tp'] for row in cases)
    fp = sum(len(row['fp']) for row in cases)
    fn = sum(len(row['fn']) for row in cases)
    size = snapshot.weight.numerator
    alpha = Fraction(size, snapshot.weight.denominator) if snapshot.weight.denominator else Fraction()
    denominator = 2 * tp + fp + fn
    attempts = bundle.attempts()
    if bundle.plan.execution_mode == 'live':
        authority = read_run_authorization(bundle, 'v5-authorized')
        for row in attempts:
            attempt_id = row['attempt_id']
            path = bundle.task_ledger / 'reservations' / f'{bundle.manifest["experiment_id"]}-{attempt_id}.json'
            reservation = read_record(path)
            if (reservation['authorization'] != authority['authorization']
                    or reservation['request'] != row['request'] or reservation['attempt_id'] != attempt_id):
                raise ValueError('Retained native attempt differs from the authorized reservation')
    operations = {'attempts': len(attempts), 'judge_failures': judge_failures,
                  'candidate_receipts': [{'id': row['attempt_id'], 'status': row['status'],
                                          'usage': row.get('response', {}).get('usage'),
                                          'latency': row.get('provider_seconds')} for row in attempts]}
    state = ('cancelled' if (bundle.path / 'v5-cancel.json').exists() else
             'partial' if any(row['outcome'] == 'unattempted' for row in cases) else 'complete')
    return EvaluationResult(run_id=identity, snapshot=snapshot.digest, state=state,
        graph_f1=2 * tp / denominator if denominator else 0.0,
        evidence_adjusted_f1=(float(2 * tp / (denominator + alpha * incomplete)) if size and denominator else None),
        evidence_support=support / size if size else None, proof_completion=completed / size if size else None,
        multi_source_coverage=float(sum(joint) / len(joint)) if joint else None,
        true_positive=tp, false_positive=fp, false_negative=fn, annotation_numerator=size,
        annotation_denominator=snapshot.weight.denominator, incomplete_recovered=incomplete,
        evidence_state='complete_with_warnings' if judge_failures else 'exact_only' if exact_only else 'complete',
        cases=tuple(cases), operations=operations)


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


def _proof(bundle, case, target, actual, judge):
    required = {(member.source_id, member.quote) for route in target.alternatives for member in route.members}
    members = tuple(Quotation(id=f'M{i}', source=source, text=quote)
                    for i, (source, quote) in enumerate(sorted(required)))
    quotes = tuple(Quotation(id=f'Q{i}', source=source, text=quote)
                   for i, (source, quote) in enumerate(sorted(actual)))
    texts = {source.id: source.text for source in case.reference.sources}
    occurrences = {quote.id: quotation_occurrences(texts[quote.source], quote.id, quote.text) for quote in quotes}
    packet = make_packet(target.edge, members, quotes, occurrences)
    matched = set(exact_matches(members, quotes))
    status = 'exact'
    if packet:
        status = 'exact_only'
        attempt_id = f'evidence-{value_digest([case.case_id, target.edge])}'
        request = {'stage': 'v5_evidence_equivalence', 'packet': packet.model_dump(mode='json'),
                   'prompt_digest': checksum(SYSTEM_PROMPT.encode())}
        receipt = bundle.attempt(attempt_id)
        if receipt is None and judge and not (bundle.path / 'v5-cancel.json').exists():
            if bundle.reserve(attempt_id, request):
                started = perf_counter()
                try:
                    response = judge(packet)
                    response_record = {'status': 'completed', 'response': response.model_dump(mode='json')}
                except Exception as error:
                    response_record = {'status': 'provider_error', 'error_type': type(error).__name__}
                bundle.complete(attempt_id, {**response_record, 'provider_seconds': perf_counter() - started})
            receipt = bundle.attempt(attempt_id)
        if receipt is not None:
            if receipt['request'] != request:
                raise ValueError('Retained semantic Evidence packet differs')
            try:
                if receipt['status'] != 'completed':
                    raise ValueError('Semantic Evidence provider failed')
                judgment = parse_judgment(packet, ModelResponse.model_validate(receipt['response']))
                matched.update(row.member_id for row in judgment.decisions if row.verdict == 'Equivalent')
                status = 'judged'
            except ValueError:
                status = 'failed'
    found = {(member.source, member.text) for member in members if member.id in matched}
    routes = [{(member.source_id, member.quote) for member in route.members} for route in target.alternatives]
    return max(Fraction(len(route & found), len(route)) for route in routes), status, sorted(required - found)

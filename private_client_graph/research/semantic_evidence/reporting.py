"""Regenerate unverified comparisons from the fixed plan and retained observations."""
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from benchmark_v3.evaluation_protocol import GraphCounts
from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.benchmark_v4 import configured_custody, load_workload
from private_client_graph.research.evidence_stage import EvidenceContract, PAIR_EVIDENCE_CONTRACT

from .assessment import (
    SETTINGS, SYSTEM_PROMPT, AssessmentRequest, Plan, Receipt, ReservationSnapshot, exceeded_envelope,
    execution_active, frozen_rates, open_plan, read_receipt, reservation_snapshot, upper_cost, validate_judge_response,
)
from .inputs import VERSION, AssessmentInputs, Item, extract_inputs
from .judging import Judgment, Quotation, resolve_citation
from .pairs import Comparison
from .source_context import QuotationOccurrence
from .store import find

METHODOLOGY = 'Ground-Truth-Aligned Evidence Evaluation'
EVIDENCE_PENALTY_WEIGHT = Fraction(71, 113)
EvaluationState = Literal['exact_only', 'pending', 'complete', 'complete_with_failures']
SCOPE_NOTE = ('Approved members define the comparison. Bounded Source context can clarify or qualify '
              'an attachment. Model-assessed equivalence has no independent verification.')


def report_run(root: Path, run_id: str, *, supplementary: bool = False) -> dict[str, Any]:
    directory = find(root, run_id, supplementary=supplementary)
    if directory is not None:
        return report(directory)
    if supplementary:
        raise ValueError(f'No supplementary Semantic Evidence assessment for Run {run_id}')
    custody = configured_custody()
    if custody is None:
        raise ValueError('Evaluation requires the verified private Benchmark v4 custody')
    bundle = Bundle.open(root / run_id)
    inputs = extract_inputs(bundle.path, load_workload(custody))
    if isinstance(bundle.plan, RunPlan) and bundle.plan.evidence_stage:
        stage = bundle.plan.evidence_stage
        return _baseline(inputs, 'pending', prompt_sha256=stage.prompt_sha256, version=stage.scorer)
    return exact_report(inputs)


def exact_report(inputs: AssessmentInputs) -> dict[str, Any]:
    """Read a completed Run's exact baseline without freezing a plan or spending."""
    return _baseline(inputs, 'exact_only')


def _baseline(inputs: AssessmentInputs, state: EvaluationState, *, prompt_sha256: str | None = None,
              version: EvidenceContract = VERSION) -> dict[str, Any]:
    targets = [_row(item, {'status': _initial_status(item)}) for item in inputs.targets]
    return _report(inputs, targets, state=state, prompt_sha256=prompt_sha256, version=version)


def report(directory: Path) -> dict[str, Any]:
    plan, digest, task = open_plan(directory)
    reservations = reservation_snapshot(plan, digest, task)
    if plan.version == PAIR_EVIDENCE_CONTRACT:
        targets = _pair_targets(directory, plan, reservations)
    else:
        targets = [_row(item, _assessment_outcome(directory, plan, item, reservations))
                   for item in plan.inputs.targets]
    return _report(plan.inputs, targets, state=_assessment_state(targets), digest=digest,
                   operations=_operations(plan, targets, reservations.ids),
                   prompt_sha256=checksum(plan.system_prompt.encode()), version=plan.version)


_PENDING = ('interrupted', 'awaiting_receipt', 'unattempted')
_FAILED = ('invalid_judgment', 'provider_failed', 'request_over_limit')


def _assessment_state(targets: list[dict[str, Any]]) -> EvaluationState:
    statuses = {row['status'] for row in targets}
    if statuses.intersection(_PENDING):
        return 'pending'
    if statuses.intersection(_FAILED):
        return 'complete_with_failures'
    return 'complete'


def _report(inputs: AssessmentInputs, targets: list[dict[str, Any]], *, state: EvaluationState,
            digest: str | None = None, operations: dict[str, Any] | None = None,
            prompt_sha256: str | None = None, version: EvidenceContract = VERSION) -> dict[str, Any]:
    quality = inputs.evidence_quality
    qualified = quality.qualified_graph
    exact_only = state == 'exact_only' or (state == 'pending' and version == VERSION)
    evidence = _target_summary(targets, exact_only=exact_only)
    recovered = sum(row['deterministic']['exact_outcome'] in ('complete', 'incomplete') for row in targets)
    adjusted = _evidence_adjusted_f1(
        qualified.counts,
        incomplete_recovered_proofs=recovered - evidence['proof_completion']['count'],
        proofs_completed_by_equivalence=0 if exact_only else evidence['newly_completed_proofs'],
    ) if qualified else None
    return {
        'assessment': version,
        'methodology': METHODOLOGY,
        'state': state,
        'scope_note': SCOPE_NOTE,
        'plan_sha256': digest,
        'extractor_run': inputs.extractor_run,
        'run_id': inputs.extractor_run,
        'evaluator': {
            'version': version,
            'prompt_sha256': prompt_sha256 or checksum(SYSTEM_PROMPT.encode()),
            'model': SETTINGS.model,
            'settings': SETTINGS.model_dump(mode='json'),
            'observation_origin': quality.observation_origin,
        },
        'extractor_manifest_sha256': inputs.extractor_manifest_sha256,
        'graph_f1': qualified.model_dump(mode='json') if qualified else None,
        'evidence_adjusted_f1': adjusted,
        'proof_population': {
            'true_positives_without_formal_targets': qualified.counts.tp - recovered,
            'unrecovered_formal_targets': evidence['formal_targets'] - recovered,
        } if qualified else None,
        'deterministic_baseline': {
            'report_version': quality.version,
            'benchmark_sha256': quality.scope_sha256,
            'qualified_reference_sha256': quality.qualified_reference_sha256,
            'scorer_sha256': quality.scoring_sha256,
            'proof_completion': quality.complete_proof.model_dump(mode='json'),
            'multi_source_evidence_coverage': quality.joint_only_coverage.model_dump(mode='json'),
        },
        'target_summary': evidence,
        'operations': operations,
        'targets': targets,
    }


def _evidence_adjusted_f1(counts: GraphCounts, *, incomplete_recovered_proofs: int,
                          proofs_completed_by_equivalence: int) -> dict[str, int | float]:
    numerator = 2 * counts.tp
    penalty = EVIDENCE_PENALTY_WEIGHT * incomplete_recovered_proofs
    denominator = numerator + counts.fp + counts.fn + penalty
    return {
        'f1': float(numerator / denominator) if denominator else 0.0,
        'incomplete_recovered_proofs': incomplete_recovered_proofs,
        'penalty_units': float(penalty),
        'weight_numerator': EVIDENCE_PENALTY_WEIGHT.numerator,
        'weight_denominator': EVIDENCE_PENALTY_WEIGHT.denominator,
        'proofs_completed_by_equivalence': proofs_completed_by_equivalence,
    }


def _target_summary(targets: list[dict[str, Any]], *, exact_only: bool) -> dict[str, Any]:
    coverage = [_best_coverage(row, exact_only=exact_only) for row in targets]
    multi_source = [value for row, value in zip(targets, coverage, strict=True) if row['deterministic']['joint_only']]
    total_coverage = sum(multi_source, Fraction())
    return {
        'formal_targets': len(targets),
        'semantic_outcomes': dict(Counter(row['status'] for row in targets)),
        'pair_verdicts': dict(Counter(decision['verdict'] for row in targets for decision in row['decisions'])),
        'candidate_pairs': sum(len(row['candidate_pairs']) for row in targets),
        'evidence_support': _target_rate(sum(value > 0 for value in coverage), len(targets)),
        'proof_completion': _target_rate(sum(value == 1 for value in coverage), len(targets)),
        'multi_source_evidence_coverage': {
            'targets': len(multi_source),
            'matched_target_equivalents': float(total_coverage),
            'mean': float(total_coverage / len(multi_source)) if multi_source else None,
        },
        'exact_matched_members': sum(len(row['exact_matches']) for row in targets),
        'unmatched_required_members': sum(len(row['members']) - len(row['exact_matches']) - len(row['semantic_members'])
                                          for row in targets),
        'targets_with_added_matches': sum(bool(row['semantic_members']) for row in targets),
        'additional_matched_members': sum(len(row['semantic_members']) for row in targets),
        'newly_completed_proofs': sum(row['deterministic']['exact_outcome'] != 'complete'
                                      and any(route['complete'] for route in row['routes']) for row in targets),
    }


def _best_coverage(row: dict[str, Any], *, exact_only: bool) -> Fraction:
    exact = row['exact_matches']
    return max(Fraction(sum(not exact_only or member in exact for member in route['matched_members']),
                        len(route['members'])) for route in row['routes'])


def _target_rate(count: int, targets: int) -> dict[str, int | float | None]:
    return {'count': count, 'targets': targets, 'rate': count / targets if targets else None}


def _row(item: Item, outcome: dict[str, Any]) -> dict[str, Any]:
    packet = item.packet
    row: dict[str, Any] = {
        'id': item.id,
        'condition': item.condition,
        'family': item.family,
        'edge': item.edge,
        'deterministic': item.baseline.model_dump(mode='json'),
        'members': [_attributed(quote, item) for quote in item.members],
        'quotations': [_attributed(quote, item) for quote in item.quotations],
        'exact_matches': item.exact,
        'candidate_pairs': [pair.model_dump(mode='json') for pair in packet.pairs] if packet else [],
        'decisions': [],
    }
    row.update(outcome)
    semantic = {decision['member_id'] for decision in row['decisions'] if decision['verdict'] == 'Equivalent'}
    matched = set(row['exact_matches']) | semantic
    row['semantic_members'] = sorted(semantic)
    row['routes'] = [{
        'members': list(route),
        'matched_members': [member for member in route if member in matched],
        'complete': matched.issuperset(route),
    } for route in item.alternatives]
    return row


def _attributed(quote: Quotation, item: Item) -> dict[str, Any]:
    return {**quote.model_dump(mode='json'), 'source_id': item.source_ids[quote.source]}


def _initial_status(item: Item) -> str:
    if item.baseline.exact_outcome in ('missing_relationship', 'unavailable_graph'):
        return 'deterministic_delivery_failure'
    return 'unattempted' if item.packet is not None else 'no_eligible_comparison'


def _assessment_outcome(directory: Path, plan: Plan, item: Item, reservations: ReservationSnapshot) -> dict[str, Any]:
    initial = _initial_status(item)
    if initial != 'unattempted':
        return {'status': initial}
    if plan.over_limit(item):
        return {'status': 'request_over_limit', 'error': 'The verified comparison exceeds the approved judge input limit.'}
    return _request_outcome(directory, plan, item, reservations)


def _request_outcome(directory: Path, plan: Plan, item: AssessmentRequest,
                     reservations: ReservationSnapshot) -> dict[str, Any]:
    outcome: dict[str, Any] = {'request_sha256': plan.request_sha256[item.id]}
    reused = plan.reused.get(item.id)
    receipt = reused.receipt if reused else read_receipt(directory, plan, item, reservations)
    if receipt is None:
        if item.id not in reservations.ids:
            return {**outcome, 'status': 'unattempted'}
        return {**outcome, 'status': 'awaiting_receipt' if execution_active(directory, item) else 'interrupted'}
    if reused:
        outcome['reuse'] = {'origin_run': reused.origin_run, 'origin_plan_sha256': reused.origin_plan_sha256,
                            'origin_request_sha256': receipt.request_sha256,
                            'origin_receipt_sha256': reused.origin_receipt_sha256}
    else:
        outcome['provider'] = _provider_details(plan, receipt)
    if receipt.response is None:
        return {**outcome, 'status': 'provider_failed', 'error': receipt.provider_error}
    try:
        judgment = validate_judge_response(plan, item, receipt.response)
    except ValueError as error:
        content = receipt.response.raw_response.get('content')
        return {**outcome, 'status': 'invalid_judgment', 'error': str(error),
                'invalid_response': content if isinstance(content, str) else None}
    if isinstance(item, Comparison):
        judgment = item.target_judgment(judgment)
        occurrences = {item.pair.quotation_id: item.target.occurrences[item.pair.quotation_id]}
    else:
        packet = item.packet
        assert packet is not None
        occurrences = packet.occurrences
    details = {**outcome, 'status': 'judged',
               'decisions': [decision.model_dump(mode='json') for decision in judgment.decisions]}
    if isinstance(item, Item):
        details['context_occurrences'] = _occurrence_rows(occurrences)
    return {**details, **_context_diagnostics(occurrences, judgment)}


def _pair_targets(directory: Path, plan: Plan, reservations: ReservationSnapshot) -> list[dict[str, Any]]:
    admitted = {item.id for item in plan.payable} | plan.reused.keys()
    by_target: dict[str, list[dict[str, Any]]] = {}
    for item in plan.eligible:
        assert isinstance(item, Comparison)
        if item.id in admitted:
            outcome = _request_outcome(directory, plan, item, reservations)
        else:
            limit = 'input envelope' if plan.over_limit(item) else 'Workbench call ceiling'
            outcome = {'status': 'request_over_limit', 'error': f'The comparison exceeds the approved {limit}.'}
        by_target.setdefault(item.target.id, []).append({
            'id': item.id, **item.pair.model_dump(), 'exact_context': item.exact_context, **outcome,
        })
    return [_row(item, _pair_outcome(item, by_target.get(item.id, []))) for item in plan.inputs.targets]


def _pair_outcome(item: Item, outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    if not outcomes:
        return {'status': _initial_status(item)}
    statuses = {outcome['status'] for outcome in outcomes}
    status = next((candidate for candidate in (*_PENDING, *_FAILED) if candidate in statuses), 'judged')
    keys = ('decisions', 'context_findings', 'exact_context_reviews')
    diagnostics = {key: [entry for outcome in outcomes for entry in outcome.pop(key, [])] for key in keys}
    return {'status': status, 'assessments': outcomes, **diagnostics,
            'error': next((outcome['error'] for outcome in outcomes if 'error' in outcome), None),
            'context_occurrences': _occurrence_rows(item.occurrences)}


def _occurrence_rows(groups: dict[str, tuple[QuotationOccurrence, ...]]) -> dict[str, list[dict[str, Any]]]:
    return {identity: [entry.model_dump(mode='json') for entry in entries] for identity, entries in groups.items()}


def _context_diagnostics(groups: dict[str, tuple[QuotationOccurrence, ...]], judgment: Judgment) -> dict[str, Any]:
    occurrences = {occurrence.id: occurrence for group in groups.values() for occurrence in group}
    findings = [
        {'member_id': decision.member_id, 'quotation_id': decision.quotation_id,
         'occurrence_id': result.id, 'span': resolve_citation(occurrences[result.id], citation).model_dump()}
        for decision in judgment.decisions for result in decision.occurrences for citation in result.citations
    ]
    exact_reviews = [
        {'member_id': review.member_id, 'quotation_id': review.quotation_id,
         'flags': [{'occurrence_id': flag.occurrence_id, 'reason': flag.reason,
                    'span': resolve_citation(occurrences[flag.occurrence_id], flag.citation).model_dump()}
                   for flag in review.flags]}
        for review in judgment.exact_context_reviews
    ]
    return {'context_findings': findings, 'exact_context_reviews': exact_reviews}


def _provider_details(plan: Plan, receipt: Receipt) -> dict[str, Any]:
    details: dict[str, Any] = {'latency_seconds': receipt.latency_seconds, 'estimated_peak_usd': None}
    response = receipt.response
    if response is None:
        return {**details, 'status_code': receipt.provider_status_code}
    usage = response.usage
    estimate = None
    if usage.input_tokens is not None and usage.output_tokens is not None:
        estimate = (usage.input_tokens * plan.pricing.input_per_million
                    + usage.output_tokens * plan.pricing.output_per_million) / 1_000_000
    return {**details, 'usage': usage.model_dump(mode='json'), 'estimated_peak_usd': estimate,
            'returned_model': response.returned_model, 'exceeded_envelope': exceeded_envelope(plan, response),
            'finish_reason': response.raw_response.get('response_metadata', {}).get('finish_reason')}


def _operations(plan: Plan, rows: list[dict[str, Any]], reservations: frozenset[str]) -> dict[str, Any]:
    outcomes = [outcome for row in rows for outcome in row.get('assessments', [row])]
    providers = [outcome['provider'] for outcome in outcomes if 'provider' in outcome]
    costs = [provider['estimated_peak_usd'] for provider in providers if provider['estimated_peak_usd'] is not None]
    latencies = [provider['latency_seconds'] for provider in providers]
    return {
        'requested_model': plan.settings.model,
        'planned_attempts': plan.max_calls,
        'task_call_ceiling': plan.task_limit,
        'reserved_attempts': len(reservations),
        'completed_attempts': len(providers),
        'reused_judgments': len(plan.reused),
        'usd_ceiling': str(plan.max_usd),
        'maximum_estimated_peak_usd': str(upper_cost(plan, frozen_rates(plan))),
        'known_estimated_peak_usd': sum(costs) if costs else None,
        'reserved_attempts_without_usage': len(reservations) - len(costs),
        'mean_latency_seconds': sum(latencies) / len(latencies) if latencies else None,
        'returned_models': sorted({provider['returned_model'] for provider in providers if provider.get('returned_model')}),
    }

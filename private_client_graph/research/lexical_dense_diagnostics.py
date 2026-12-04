"""Evaluator-only comparison of exact Source coverage in three retrieved contexts."""
from collections.abc import Mapping, Sequence, Set
from dataclasses import asdict
from decimal import Decimal
from math import ceil
from typing import Any

from benchmark_v3.replay_evidence import EvidencePair
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket
from private_client_graph.models.source import Source

from .benchmark_v4 import BenchmarkWorkload
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .dense_contracts import DenseRetrievalReceipt
from .evidence_quality import ProofMatch, match_proof_routes
from .lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from .lexical_dense_run import verify_lexical_dense_condition
from .metrics import estimate_cost
from .plan import Pricing
from .provider import ModelSettings, TokenUsage
from .retrieval_contracts import RetrievalReceipt
from .retrieval_diagnostics import covered_members
from .source_passages import SourceInterval


def describe_roster(run_id: str, settings: ModelSettings, retrieval: FrozenLexicalDenseRetrievalPlan,
                    workload: BenchmarkWorkload, origin: DiscoveryOrigin, historical: Mapping[str, dict]) -> dict:
    """Compare independently verified Condition receipts across the same frozen Discovery origin."""
    qualified = dict(zip((item.sample_id for item in workload.roster.inputs[:-1]), workload.qualified, strict=True))
    reference = {(member.source_id, member.quote) for row in workload.consensus.relationships
                 for route in row.routes if route.approved for member in route.members}
    conditions = {}
    for identity in retrieval.conditions:
        packet = origin.packets.get(f'{identity}_fresh_01')
        derived = verify_lexical_dense_condition(retrieval, run_id, identity,
                                                 origin.lineage.conditions[identity], packet, settings)
        traces = {name: rows[identity] for name, rows in historical.items()}
        traces['lexical_dense'] = {
            'queries': [asdict(row) for row in derived.trace.queries] if derived.trace else [],
            'decisions': [asdict(row) for row in derived.trace.assembly.decisions] if derived.trace else [],
        }
        receipts = {'lexical_dense': derived.receipt,
                    'bm25': RetrievalReceipt.model_validate(traces['bm25']['receipt']),
                    'dense': DenseRetrievalReceipt.model_validate(traces['dense']['receipt'])}
        row = {'context': {name: _receipt_context(receipt) for name, receipt in receipts.items()},
               'verification_timing': asdict(derived.timing) if derived.timing is not None else None}
        if packet is not None:
            spans = {name: tuple(SourceInterval(item.source_id, item.start, item.end) for item in receipt.intervals)
                     for name, receipt in receipts.items()}
            quotes = {(quote.source_id, quote.supporting_text) for quote in packet.evidence}
            row['assembly'] = {name: describe_assembly(packet, selected, traces[name].get('queries', ()),
                                                       traces[name].get('decisions', ()))
                               for name, selected in spans.items()}
            if identity in qualified:
                proofs = match_proof_routes(qualified[identity].frozen.saved, None)
                row['excerpts'] = compare_retrieval_coverage(packet.sources, spans, proofs, quotes)
            else:
                row['excerpts'] = compare_retrieval_coverage(packet.sources, spans, (), quotes)
                row['reference_quotes'] = compare_consensus_quotes(packet.sources, spans, reference, quotes)
        conditions[identity] = row
    return conditions


def _receipt_context(receipt: RetrievalReceipt) -> dict:
    return {'disposition': receipt.disposition, 'documentary_bytes': receipt.documentary_bytes,
            'budget_bytes': receipt.documentary_limit, 'rendered_request_bytes': receipt.rendered_request_bytes,
            'budget_occupancy': (receipt.documentary_bytes / receipt.documentary_limit
                                 if receipt.documentary_limit else None)}


def compare_retrieval_coverage(
    sources: Sequence[Source],
    excerpts: Mapping[str, Sequence[SourceInterval]],
    proofs: Sequence[ProofMatch],
    worker_quotations: Set[EvidencePair],
) -> dict:
    """Measure selected interval identity, rendered overlap and approved proof coverage."""
    combined = 'lexical_dense'
    if set(excerpts) != {combined, 'bm25', 'dense'}:
        raise ValueError('Retrieval coverage requires the three matched treatments')
    by_id = {source.id: source.text for source in sources}
    consolidated = {name: _consolidated_spans(spans, by_id) for name, spans in excerpts.items()}
    members = {member for proof in proofs for route in proof.routes for member in route.required}
    worker = members & worker_quotations
    retrieved = {name: covered_members(sources, spans, members) for name, spans in consolidated.items()}
    coverage = {name: {'excerpt': matches, 'worker': worker, 'union': matches | worker}
                for name, matches in retrieved.items()}
    routes = {name: {scope: _complete_routes(proofs, matches) for scope, matches in scopes.items()}
              for name, scopes in coverage.items()}
    span_bytes = {name: _span_bytes(by_id, spans) for name, spans in consolidated.items()}
    results: dict[str, Any] = {
        'proof_targets': len(proofs),
        'distinct_required_members': len(members),
        'treatments': {name: {scope: {
            'members': len(matches),
            'complete_routes': len(routes[name][scope]),
            'complete_targets': len({edge for edge, _ in routes[name][scope]}),
        } for scope, matches in scopes.items()} for name, scopes in coverage.items()},
    }
    for control in ('bm25', 'dense'):
        overlap = _span_intersection(consolidated[combined], consolidated[control])
        shared_bytes = _span_bytes(by_id, overlap)
        left, right = set(excerpts[combined]), set(excerpts[control])
        results[f'versus_{control}'] = {
            'shared_intervals': _render_intervals(left & right),
            'lexical_dense_only_intervals': _render_intervals(left - right),
            'comparator_only_intervals': _render_intervals(right - left),
            'shared_rendered_bytes': shared_bytes,
            'lexical_dense_only_rendered_bytes': span_bytes[combined] - shared_bytes,
            'comparator_only_rendered_bytes': span_bytes[control] - shared_bytes,
            'proof_changes': {scope: {
                'members_gained': sorted(matches - coverage[control][scope]),
                'members_lost': sorted(coverage[control][scope] - matches),
                'routes_gained': _render_routes(routes[combined][scope] - routes[control][scope]),
                'routes_lost': _render_routes(routes[control][scope] - routes[combined][scope]),
            } for scope, matches in coverage[combined].items()},
        }
    return results


def compare_consensus_quotes(sources: Sequence[Source], excerpts: Mapping[str, Sequence[SourceInterval]],
                             reference: set[EvidencePair], worker_quotes: set[EvidencePair]) -> dict:
    """Report U8 exact documentary retrieval separately from qualified proof routes."""
    by_id = {source.id: source.text for source in sources}
    worker = worker_quotes & reference
    report = {}
    for name, intervals in excerpts.items():
        retrieved = covered_members(sources, _consolidated_spans(intervals, by_id), reference)
        report[name] = {'reference_quotes': len(reference), 'excerpt_quotes': len(retrieved),
                        'worker_quotes': len(worker), 'combined_quotes': len(retrieved | worker)}
    return report


def describe_assembly(packet: ReconciliationPacket, excerpts: Sequence[SourceInterval],
                      queries: Sequence[dict], decisions: Sequence[dict]) -> dict:
    """Connect selected passages to worker references and the assembly decision scopes."""
    by_id = {source.id: source.text for source in packet.sources}
    selected = _consolidated_spans(excerpts, by_id)
    quotations = {quote.reference: (quote.source_id, quote.supporting_text) for quote in packet.evidence}
    covered = covered_members(packet.sources, selected, set(quotations.values()))
    references = {reference for reference, quote in quotations.items() if quote in covered}
    origins = {tuple(origin['relationship']) for query in queries for origin in query['origins']}
    admissions = {tuple(row['relationship']) for row in decisions if row['outcome'] == 'selected'}
    represented = {tuple(row['relationship']) for row in decisions if row['outcome'] in ('selected', 'covered')}
    findings: dict[str, dict[str, list[str]]] = {}
    candidates: dict[str, list[str]] = {'with_excerpt': [], 'without_excerpt': []}
    for worker in packet.workers.values():
        for candidate in worker.candidates:
            key = 'with_excerpt' if candidate.evidence_reference in references else 'without_excerpt'
            candidates[key].append(candidate.reference)
        for finding in worker.findings:
            group = findings.setdefault(finding.finding.kind, {'with_excerpt': [], 'without_excerpt': []})
            key = 'with_excerpt' if references.intersection(finding.evidence_references) else 'without_excerpt'
            group[key].append(finding.reference)
    return {'registered_quotes': len(quotations), 'registered_quotes_with_excerpt': len(references),
            'relationships_with_queries': sorted(origins), 'relationships_admitting_passages': sorted(admissions),
            'relationships_with_selected_or_covered_passages': sorted(represented),
            'relationships_without_passages': sorted(origins - represented),
            'candidate_references': candidates, 'documentary_findings_by_kind': findings}


def estimate_reconciliation_spend(request_bytes: Mapping[str, int], historical: Mapping[str, Sequence[tuple[int, TokenUsage]]],
                                  pricing: Pricing) -> dict:
    """Project same-Condition receipt usage under observed cache and uncached scenarios."""
    lows = []
    highs = []
    unknown = []
    for condition, current_bytes in request_bytes.items():
        scenarios = [_scaled_costs(current_bytes, reference_bytes, usage, pricing)
                     for reference_bytes, usage in historical.get(condition, ())]
        known = [cost for cost in scenarios if cost is not None]
        if known:
            lows.append(min(low for low, _ in known))
            highs.append(max(high for _, high in known))
        else:
            unknown.append(condition)
    return {'observed_cache_low_usd': sum(lows, Decimal(0)), 'uncached_high_usd': sum(highs, Decimal(0)),
            'estimated_slots': len(lows), 'unknown_slots': unknown,
            'assumption': 'Scale historical input and cached tokens by same-Condition rendered byte ratios. '
                          'Keep historical output tokens. Use zero cache for unknown cache splits and for the upper scenario.'}


def _scaled_costs(current_bytes: int, reference_bytes: int, usage: TokenUsage,
                  pricing: Pricing) -> tuple[Decimal, Decimal] | None:
    if reference_bytes <= 0 or usage.input_tokens is None or usage.output_tokens is None:
        return None
    ratio = Decimal(current_bytes) / reference_bytes
    scaled = TokenUsage(input_tokens=ceil(usage.input_tokens * ratio),
                        output_tokens=usage.output_tokens,
                        cached_tokens=ceil((usage.cached_tokens or 0) * ratio))
    observed = estimate_cost(scaled, pricing)
    uncached = estimate_cost(scaled.model_copy(update={'cached_tokens': 0}), pricing)
    if observed is None or uncached is None:
        return None
    return Decimal(str(observed)), Decimal(str(uncached))


def _complete_routes(proofs: Sequence[ProofMatch], members: set[EvidencePair]) -> set[tuple[tuple[str, str, str], int]]:
    return {(proof.edge, index) for proof in proofs for index, route in enumerate(proof.routes, 1)
            if members.issuperset(route.required)}


def _render_routes(routes: set[tuple[tuple[str, str, str], int]]) -> list[dict]:
    return [{'edge': edge, 'alternative': index} for edge, index in sorted(routes)]


def _render_intervals(intervals: set[SourceInterval]) -> list[dict]:
    return [asdict(span) for span in sorted(intervals, key=lambda row: (row.source_id, row.start, row.end))]


def _consolidated_spans(spans: Sequence[SourceInterval], sources: Mapping[str, str]) -> list[SourceInterval]:
    merged: list[SourceInterval] = []
    for span in sorted(spans, key=lambda row: (row.source_id, row.start, row.end)):
        if span.source_id not in sources or not 0 <= span.start < span.end <= len(sources[span.source_id]):
            raise ValueError('Selected interval is outside the frozen Sources')
        previous = merged[-1] if merged else None
        if previous and previous.source_id == span.source_id and span.start <= previous.end:
            merged[-1] = SourceInterval(span.source_id, previous.start, max(previous.end, span.end))
        else:
            merged.append(span)
    return merged


def _span_intersection(left: Sequence[SourceInterval], right: Sequence[SourceInterval]) -> list[SourceInterval]:
    return [SourceInterval(first.source_id, max(first.start, second.start), min(first.end, second.end))
            for first in left for second in right if first.source_id == second.source_id
            and max(first.start, second.start) < min(first.end, second.end)]


def _span_bytes(sources: Mapping[str, str], spans: Sequence[SourceInterval]) -> int:
    return sum(len(sources[span.source_id][span.start:span.end].encode()) for span in spans)

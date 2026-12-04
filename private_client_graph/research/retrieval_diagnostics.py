"""Evaluator-only documentary coverage over a replayed retrieval Condition."""
import argparse
import json
from collections.abc import Sequence, Set
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmark_v3.replay_evidence import EvidencePair
from private_client_graph.models.source import Source

from .artifacts import Bundle
from .benchmark_v4 import BenchmarkWorkload, configured_custody, load_workload
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .evidence_quality import ProofMatch, match_proof_routes
from .dense_contracts import DenseRetrievalReceipt, FrozenDenseRetrievalPlan
from .lexical_dense_run import LexicalDenseDerivation
from .retrieval_execution import inspect_registered_retrieval
from .retrieved_context_strategy import RetrievedContext
from .source_passages import SourceInterval


def quotation_locations(source: Source, quote: str) -> tuple[SourceInterval, ...]:
    if not quote:
        return ()
    occurrences = []
    offset = source.text.find(quote)
    while offset >= 0:
        occurrences.append(SourceInterval(source.id, offset, offset + len(quote)))
        offset = source.text.find(quote, offset + 1)
    return tuple(occurrences)


def covered_members(sources: Sequence[Source], intervals: Sequence[SourceInterval],
                    members: Set[EvidencePair]) -> set[EvidencePair]:
    by_id = {source.id: source for source in sources}
    return {member for member in members if member[0] in by_id and any(
        _contains(interval, match) for match in quotation_locations(by_id[member[0]], member[1])
        for interval in intervals)}


def diagnose_condition(bundle: Bundle, workload: BenchmarkWorkload, condition_id: str) -> dict:
    derived = inspect_registered_retrieval(bundle, workload, condition_id)
    receipt = derived.receipt
    trace, prepared = derived.trace, derived.prepared
    report: dict[str, Any] = {'receipt': receipt.model_dump(mode='json'), 'receipt_sha256': receipt.digest}
    if trace is None or prepared is None:
        return report
    projection = prepared.request.retrieved_reconciliation
    assert projection is not None
    sources = prepared.authoritative_sources
    by_id = {source.id: source for source in sources}
    selected = tuple(SourceInterval(span.source_id, span.start, span.end) for span in receipt.intervals)
    worker_quotes = {(q.source_id, q.supporting_text) for q in projection.evidence}
    quote_refs = {q.reference: (q.source_id, q.supporting_text) for q in projection.evidence}
    findings = [row for worker in projection.workers.values() for row in worker.findings]
    retrieved_finding_refs = {row.reference for row in findings if covered_members(sources, selected,
        {quote_refs[ref] for ref in row.evidence_references if ref is not None})}
    matched_sources = {span.source_id for span in selected}
    query_keys = {origin.relationship for query in trace.queries for origin in query.origins}
    covered_keys = {origin.relationship for ranked in trace.rankings for origin in ranked.query.origins
                    if any(_contains(span, hit.interval) for hit in ranked.passages for span in selected)}
    rank_intervals = [hit.interval for ranked in trace.rankings for hit in ranked.passages]
    report.update(queries=[asdict(query) for query in trace.queries],
        rankings=[{'query_id': row.query.id, 'hits': [dict(interval=asdict(hit.interval), score=hit.score.hex())
                    for hit in row.passages]} for row in trace.rankings],
        decisions=[asdict(decision) for decision in trace.assembly.decisions],
        source_count=len(sources), selected_source_count=len(matched_sources),
        relationships_with_queries=len(query_keys), relationships_with_selected_hits=len(covered_keys),
        findings_with_selected_quotations=sorted(retrieved_finding_refs),
        ranked_passage_repetitions=len(rank_intervals) - len(set(rank_intervals)),
        worker_quotes_with_surroundings=sum(any(_contains(span, occurrence) and span != occurrence
            for occurrence in quotation_locations(by_id[source_id], quote) for span in selected)
            for source_id, quote in worker_quotes),
        retrieval_timings=_recorded_timing(bundle, condition_id))
    if isinstance(receipt, DenseRetrievalReceipt):
        report.pop('relationships_with_selected_hits')
        report.update(_dense_selection_diagnostics(trace, len(query_keys)))
    if isinstance(derived, LexicalDenseDerivation):
        report['rankings'] = [
            {'query_id': row.query.id, 'hits': [dict(interval=asdict(hit.interval),
                score=[hit.score.numerator, hit.score.denominator]) for hit in row.passages]}
            for row in derived.fused
        ]
    qualified_by_sample = dict(zip((item.sample_id for item in workload.roster.inputs[:-1]), workload.qualified, strict=True))
    if condition_id in qualified_by_sample:
        proofs = match_proof_routes(qualified_by_sample[condition_id].frozen.saved, None)
        report['proof_retrieval'] = _proof_coverage(proofs, sources, selected, worker_quotes)
    else:
        report['u8_reference_quotes_in_selected_passages'] = _consensus_coverage(workload, sources, selected)
    return report


def summarize_replayed_proofs(workload: BenchmarkWorkload, origin: DiscoveryOrigin,
                              retrieval: FrozenDenseRetrievalPlan) -> dict[str, int]:
    """Aggregate evaluator-only proof routes for the already replayed, admitted Conditions."""
    totals = dict(proof_targets=0, excerpts_complete=0, worker_quotations_complete=0, combined_complete=0,
                  u8_retrieved_reference_quotes=0)
    for item, condition in zip(workload.roster.inputs[:-1], workload.qualified, strict=True):
        receipt = retrieval.conditions[item.sample_id].receipt
        if not receipt.admits_attempt:
            continue
        packet = origin.packets[f'{item.sample_id}_fresh_01']
        spans = tuple(SourceInterval(span.source_id, span.start, span.end) for span in receipt.intervals)
        proofs = match_proof_routes(condition.frozen.saved, None)
        quotes = {(quote.source_id, quote.supporting_text) for quote in packet.evidence}
        coverage = _proof_coverage(proofs, packet.sources, spans, quotes)['coverage']
        totals['proof_targets'] += len(proofs)
        totals['excerpts_complete'] += coverage['excerpt']['complete_targets']
        totals['worker_quotations_complete'] += coverage['worker']['complete_targets']
        totals['combined_complete'] += coverage['union']['complete_targets']
    consensus = workload.roster.inputs[-1].sample_id
    receipt = retrieval.conditions[consensus].receipt
    if receipt.admits_attempt:
        packet = origin.packets[f'{consensus}_fresh_01']
        spans = tuple(SourceInterval(span.source_id, span.start, span.end) for span in receipt.intervals)
        totals['u8_retrieved_reference_quotes'] = _consensus_coverage(workload, packet.sources, spans)
    return totals


def _consensus_coverage(workload: BenchmarkWorkload, sources: Sequence[Source], spans: Sequence[SourceInterval]) -> int:
    adjudicated = {(member.source_id, member.quote) for relationship in workload.consensus.relationships
                   for route in relationship.routes if route.approved for member in route.members}
    return len(covered_members(sources, spans, adjudicated))


def _dense_selection_diagnostics(trace: RetrievedContext, relationship_count: int) -> dict:
    best_by_relationship: dict[tuple, dict[SourceInterval, int]] = {}
    for ranking in trace.rankings:
        for relationship in {origin.relationship for origin in ranking.query.origins}:
            best = best_by_relationship.setdefault(relationship, {})
            for ordinal, hit in enumerate(ranking.passages, 1):
                best[hit.interval] = min(best.get(hit.interval, ordinal), ordinal)
    admissions = [decision for decision in trace.assembly.decisions if decision.outcome == 'selected']
    return {'relationships_with_admitted_passages': len({decision.relationship for decision in admissions}),
            'relationships_with_queries': relationship_count,
            'selected_best_query_ranks': [best_by_relationship[decision.relationship][decision.interval]
                                          for decision in admissions],
            'documentary_budget_occupancy': (trace.documentary_bytes / trace.documentary_limit
                                             if trace.documentary_limit else None)}


def _proof_coverage(proofs: Sequence[ProofMatch], sources: Sequence[Source], selected: Sequence[SourceInterval],
                    worker_quotes: set[EvidencePair]) -> dict:
    members = {item for proof in proofs for route in proof.routes for item in route.required}
    retrieved = covered_members(sources, selected, members)
    covered = {'excerpt': retrieved, 'worker': members & worker_quotes, 'union': retrieved | (members & worker_quotes)}
    return {'targets': len(proofs), 'distinct_required_members': len(members),
            'selected_required_sources': len({source_id for source_id, _ in members}
                                              & {span.source_id for span in selected}),
            'coverage': {label: {'members': len(pairs), 'complete_targets': sum(
                any(pairs.issuperset(route.required) for route in proof.routes) for proof in proofs)}
                         for label, pairs in covered.items()}}


def _contains(outer: SourceInterval, inner: SourceInterval) -> bool:
    return outer.source_id == inner.source_id and outer.start <= inner.start and outer.end >= inner.end


def _recorded_timing(bundle: Bundle, condition_id: str) -> dict | None:
    path = bundle.path / 'retrieval-timings' / f'{condition_id}_fresh_01.json'
    return json.loads(path.read_text()) if path.is_file() else None


def main() -> None:
    from private_client_graph.workbench.historical_retrieval import read_historical_diagnostics

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('condition', help='Frozen sample ID, such as v4_a0')
    args = parser.parse_args()
    custody = configured_custody()
    if custody is None:
        parser.error('Configure the private Benchmark v4 custody before inspecting retrieval')
    bundle = Bundle.open(args.run)
    historical = read_historical_diagnostics(bundle, [args.condition])
    result = (historical[args.condition] if historical is not None
              else diagnose_condition(bundle, load_workload(custody), args.condition))
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    main()

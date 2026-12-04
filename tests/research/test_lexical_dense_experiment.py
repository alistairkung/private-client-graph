from private_client_graph.models.source import Source
from private_client_graph.research.evidence_quality import ProofMatch, ProofRouteMatch
from private_client_graph.research.source_passages import SourceInterval


def test_pending_semantic_bounds_cannot_pass_q8_quality_gates():
    from decimal import Decimal

    from private_client_graph.research.retrieval_progression import ArmComparison, Bounds, evaluate_progression
    from private_client_graph.workbench.lexical_dense_experiment import _progression_treatment_scores

    perfect = {key: Bounds.point('1') for key in ('qualified_graph_f1', 'evidence_adjusted_f1',
        'evidence_support', 'proof_completion', 'multi_source_coverage')}
    treatment = _progression_treatment_scores(perfect, settled=False)
    pending = ArmComparison(perfect, treatment, Bounds.point('1'), Bounds.point('.7'), Decimal('.2'), True, ())
    assert evaluate_progression((pending, pending)).outcome == 'inconclusive'
    assert _progression_treatment_scores(perfect, settled=True) == perfect


def test_retrieval_comparison_distinguishes_recovered_combined_proof_and_rendered_span_overlap():
    from private_client_graph.research.lexical_dense_diagnostics import compare_retrieval_coverage

    sources = [
        Source(id='deed', title='Deed', text='The deed appoints Anne.'),
        Source(id='letter', title='Letter', text='Rose resigned.'),
    ]
    appointment = ('deed', 'appoints Anne')
    resignation = ('letter', 'Rose resigned')
    edge = ('Anne', 'trustee_of', 'Elm')
    proof = ProofMatch(edge, True, False, (ProofRouteMatch((appointment, resignation), frozenset()),))
    result = compare_retrieval_coverage(sources, {
        'lexical_dense': (SourceInterval('deed', 0, 14), SourceInterval('deed', 9, 23)),
        'bm25': (SourceInterval('deed', 0, 12),),
        'dense': (SourceInterval('letter', 0, 14),),
    }, [proof], {resignation})

    comparison = result['versus_bm25']
    assert comparison['shared_rendered_bytes'] == 12
    assert comparison['lexical_dense_only_rendered_bytes'] == 11
    assert comparison['shared_intervals'] == []
    assert comparison['proof_changes']['union'] == {
        'members_gained': [appointment], 'members_lost': [],
        'routes_gained': [{'edge': edge, 'alternative': 1}], 'routes_lost': [],
    }
    assert result['versus_dense']['proof_changes']['excerpt']['members_lost'] == [resignation]
    assert result['treatments']['lexical_dense']['excerpt']['complete_targets'] == 0
    assert result['treatments']['lexical_dense']['union']['complete_targets'] == 1


def test_review_estimate_sizes_requests_and_preserves_unknown_slots():
    from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING
    from private_client_graph.research.lexical_dense_diagnostics import estimate_reconciliation_spend
    from private_client_graph.research.provider import TokenUsage

    result = estimate_reconciliation_spend(
        {'v4_a0': 500, 'v4_a1': 400},
        {'v4_a0': [(1000, TokenUsage(input_tokens=1000, cached_tokens=800, output_tokens=60))]},
        AGENT_PEAK_PRICING,
    )

    assert result['estimated_slots'] == 1
    assert result['unknown_slots'] == ['v4_a1']
    assert str(result['observed_cache_low_usd']) == '0.0001044'
    assert str(result['uncached_high_usd']) == '0.000222'


def test_u8_reports_source_attributed_exact_quotation_coverage_separately():
    from private_client_graph.research.lexical_dense_diagnostics import compare_consensus_quotes

    sources = [
        Source(id='deed', title='Deed', text='Émilie signed.'),
        Source(id='letter', title='Letter', text='Émilie signed.'),
    ]
    result = compare_consensus_quotes(
        sources,
        {'bm25': (SourceInterval('deed', 0, 13),),
         'dense': (SourceInterval('letter', 0, 13),),
         'lexical_dense': (SourceInterval('letter', 0, 5), SourceInterval('letter', 5, 13))},
        {('letter', 'Émilie signed')}, {('deed', 'Émilie signed')},
    )

    assert result['bm25'] == {
        'reference_quotes': 1, 'excerpt_quotes': 0, 'worker_quotes': 0, 'combined_quotes': 0,
    }
    assert result['lexical_dense'] == result['dense'] == {
        'reference_quotes': 1, 'excerpt_quotes': 1, 'worker_quotes': 0, 'combined_quotes': 1,
    }

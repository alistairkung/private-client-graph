from decimal import Decimal


def test_progression_distinguishes_confirmed_gates_and_unresolved_cost_bounds():
    from private_client_graph.research.retrieval_progression import ArmComparison, Bounds, evaluate_progression

    exact = Bounds.point('0.90')
    quality = {metric: exact for metric in ('qualified_graph_f1', 'evidence_adjusted_f1', 'evidence_support',
                                           'proof_completion', 'multi_source_coverage')}
    control = Bounds.point('1.00')
    a = ArmComparison(quality, quality, control, Bounds.point('0.80'), Decimal('0.12'), True, ())
    b = ArmComparison(quality, quality, Bounds(Decimal('1.00'), Decimal('1.20')),
                      Bounds.point('0.98'), Decimal('0.08'), True, ())

    assert evaluate_progression((a, b)).outcome == 'passed'
    unknown = ArmComparison(quality, quality, control, Bounds(Decimal('0.96'), Decimal('1.03')),
                            Decimal('0.08'), True, ())
    assert evaluate_progression((a, unknown)).outcome == 'inconclusive'
    unavailable = ArmComparison(quality, quality, control, Bounds.point('0.80'), Decimal('0.12'), True, ('A0',))
    assert evaluate_progression((a, unavailable)).outcome == 'failed'

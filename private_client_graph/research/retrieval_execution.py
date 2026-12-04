"""Dispatch the registered retrieval receipt versions."""
from typing import TYPE_CHECKING

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket

from .dense_contracts import FrozenDenseRetrievalPlan
from .lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from .provider import ModelSettings
from .retained_inputs import RetainedDiscoveryCondition
from .retrieval_contracts import FrozenRetrievalPlan

if TYPE_CHECKING:
    from .reasoned_reconciliation import PreparedReconciliation


def verify_registered_binding(plan: FrozenRetrievalPlan) -> None:
    if isinstance(plan, FrozenLexicalDenseRetrievalPlan):
        from .lexical_dense_run import trusted_lexical_dense_binding

        if plan.binding != trusted_lexical_dense_binding():
            raise ValueError('Trusted lexical–dense implementation or runtime differs from the frozen binding')
    elif isinstance(plan, FrozenDenseRetrievalPlan):
        from .dense_run import trusted_dense_binding

        if plan.binding != trusted_dense_binding():
            raise ValueError('Trusted dense implementation or runtime differs from the frozen binding')
    else:
        from .retrieval_run import verify_retrieval_binding

        verify_retrieval_binding(plan)


def verify_registered_condition(frozen: FrozenRetrievalPlan, run_id: str, condition_id: str,
                                lineage: RetainedDiscoveryCondition, packet: ReconciliationPacket | None,
                                settings: ModelSettings) -> 'PreparedReconciliation | None':
    if isinstance(frozen, FrozenLexicalDenseRetrievalPlan):
        from .lexical_dense_run import verify_lexical_dense_condition

        return verify_lexical_dense_condition(frozen, run_id, condition_id, lineage, packet, settings).prepared
    if isinstance(frozen, FrozenDenseRetrievalPlan):
        from .dense_run import verify_dense_condition

        return verify_dense_condition(frozen, run_id, condition_id, lineage, packet, settings).prepared
    from .retrieval_run import verify_treatment_condition

    return verify_treatment_condition(frozen, run_id, condition_id, lineage, packet, settings)


def inspect_registered_retrieval(bundle, workload, condition_id: str):
    from .run_plan import RunPlan

    embedding_plans = (FrozenDenseRetrievalPlan, FrozenLexicalDenseRetrievalPlan)
    if not isinstance(bundle.plan, RunPlan) or not isinstance(bundle.plan.retrieval, embedding_plans):
        from .retrieval_run import inspect_retrieval

        return inspect_retrieval(bundle, workload, condition_id)
    from .benchmark_v4_discovery_origin import DiscoveryOrigin, verify_discovery_origin
    from .benchmark_v4_run import require_frozen_plan
    from .dense_run import verify_dense_condition

    with bundle.execution_lock(read_only=True):
        plan = require_frozen_plan(bundle, workload)
        frozen = plan.retrieval
        if not isinstance(frozen, embedding_plans) or plan.run_id is None or condition_id not in frozen.conditions:
            raise ValueError('Unknown embedding retrieval treatment Condition')
        origin = verify_discovery_origin(bundle, workload)
        if not isinstance(origin, DiscoveryOrigin):
            raise ValueError('Embedding retrieval requires verified Discovery workers')
        if isinstance(frozen, FrozenLexicalDenseRetrievalPlan):
            from .lexical_dense_run import verify_lexical_dense_condition

            return verify_lexical_dense_condition(frozen, plan.run_id, condition_id,
                origin.lineage.conditions[condition_id], origin.packets.get(f'{condition_id}_fresh_01'), plan.settings)
        return verify_dense_condition(frozen, plan.run_id, condition_id, origin.lineage.conditions[condition_id],
                                      origin.packets.get(f'{condition_id}_fresh_01'), plan.settings)

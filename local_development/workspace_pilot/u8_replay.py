"""Substitute retained U8 model responses at the three provider boundaries."""
from collections.abc import Callable
from pathlib import Path

from private_client_graph.application.dense_intake import SubstitutedProvider
from private_client_graph.extraction.final_supported_relationships import FinalSupportedResponse
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.digests import value_digest
from private_client_graph.research.parallel_discovery_replay import read_worker_receipt
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.provider import ModelRequest, ModelResponse
from private_client_graph.research.retained_inputs import input_digests

from .seed import require
from .u8_pdfs import COUNT


def replay_provider(directory: Path, observer: Callable[[ModelRequest], None] | None = None) -> SubstitutedProvider:
    dense = Bundle.open(directory)
    plan = dense.plan
    if not isinstance(plan, RunPlan) or not plan.is_dense_reconciliation or plan.retained_discovery_lineage is None:
        raise ValueError('Use the sealed Dense Benchmark v4 Run')
    lineage = plan.retained_discovery_lineage
    template, = [item for item in plan.inputs if item.sample_id == 'v4_u8']
    sources = template.sources
    if sources is None or len(sources) != COUNT:
        raise ValueError('The retained Dense Run needs all frozen U8 Sources')
    bound = lineage.conditions[template.sample_id]
    require(bound.source_digest == input_digests(template)['source_digest'], 'Replay Source commitment differs')

    parent = Bundle.open(directory.parent / lineage.run_id)
    if not isinstance(parent.plan, RunPlan):
        raise ValueError('Retained worker Run is unavailable')
    parent_slot, = [slot for slot in parent.plan.planned_slots if slot.sample_id == template.sample_id + '_fresh_01']
    final_slot, = [slot for slot in plan.planned_slots if slot.sample_id == template.sample_id + '_fresh_01']
    if parent_slot.worker_attempt_ids is None or final_slot.reconciliation_attempt_id is None:
        raise ValueError('Retained U8 attempts are incomplete')

    payloads: dict[str, dict] = {}
    for role in WORKER_ROLES:
        attempt_id = parent_slot.worker_attempt_ids[role]
        receipt = parent.attempt(attempt_id)
        require(receipt is not None and value_digest(receipt) == bound.receipt_digests[role],
                'Retained worker receipt differs')
        audit, worker = read_worker_receipt(attempt_id, receipt, sources)
        if worker is None or audit.status != 'completed':
            raise ValueError('Retained worker response is unavailable')
        payloads[role] = worker.model_dump(mode='json')
    final = dense.attempt(final_slot.reconciliation_attempt_id)
    if final is None or final['status'] != 'completed':
        raise ValueError('Retained reconciliation response is unavailable')
    payloads['reconciliation'] = FinalSupportedResponse.model_validate(
        final['response']['payload']).model_dump(mode='json')

    def dispatch(request: ModelRequest, *, max_output_tokens: int) -> ModelResponse:
        if max_output_tokens != 8192 or request.stage not in payloads:
            raise ValueError('Unexpected substituted stage or output ceiling')
        # Exact two-worker inputs and a real typed, retrieved reconciliation request
        # are required. Historic usage belongs only to the research Run.
        if request.stage in WORKER_ROLES and request.sources != sources:
            raise ValueError('Workspace snapshot differs from the frozen U8 Sources')
        if request.stage == 'reconciliation' and request.retrieved_reconciliation is None:
            raise ValueError('The Workspace job did not assemble Dense retrieval context')
        if observer is not None:
            observer(request)
        return ModelResponse(payload=payloads[request.stage])

    return dispatch

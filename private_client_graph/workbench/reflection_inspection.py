"""Expose retained review decisions and available failure artifacts to Workbench."""
from typing import Any

from pydantic import Field

from private_client_graph.research.benchmark_v4_discovery_origin import ReflectionOrigin
from private_client_graph.research.reflection_replay import build_reflection_result
from private_client_graph.research.results import ReflectionAudit, ResearchResult
from private_client_graph.research.run_plan import ObservationSlot, RunPlan


class ReflectionInspection(ReflectionAudit):
    raw_response: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra={'x-typescript-optional': True})


def project_reflection_inspection(plan: RunPlan, origin: ReflectionOrigin, slot: ObservationSlot,
                                  result: ResearchResult | None, attempt: dict | None) -> ReflectionInspection:
    replayed = result or build_reflection_result(plan, origin, slot, attempt)
    audit = replayed.reflection if replayed is not None else None
    audit = audit or ReflectionAudit(parent_run_id=origin.lineage.run_id, status='not_attempted',
                                     attempt_id=slot.reflection_attempt_id)
    # A sealed response can be retained before deterministic publication completes.
    if result is None and audit.status == 'completed':
        audit = audit.model_copy(update={'status': 'awaiting_publication'})
    raw = (attempt.get('response', {}).get('raw_response')
           if attempt and audit.decisions is None else None)
    return ReflectionInspection(**audit.model_dump(), raw_response=raw)

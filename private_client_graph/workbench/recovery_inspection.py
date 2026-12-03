"""Typed recovery publication audit with verified upstream navigation."""
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from private_client_graph.research.recovery_audit import RecoveryAudit
from private_client_graph.research.results import ResearchResult


class RecoveryProviderResponse(BaseModel):
    payload: dict[str, Any] | None = None
    raw_response: dict[str, Any] | None = None
    error_type: str | None = None


class RecoveryInspection(RecoveryAudit):
    """Operational diagnostics do not derive independent documentary judgments."""

    responses: dict[str, RecoveryProviderResponse] = Field(default_factory=dict)


def project_recovery_inspection(result: ResearchResult | None,
                                attempts: Mapping[str, dict]) -> RecoveryInspection | None:
    if result is None or result.recovery is None:
        return None
    identities = [attempt.attempt_id for flag in result.recovery.flags
                  for attempt in (flag.planning, flag.reassessment) if attempt is not None]
    responses = {identity: RecoveryProviderResponse.model_validate(attempts[identity].get('response', {}))
                 for identity in identities if identity in attempts}
    return RecoveryInspection(**result.recovery.model_dump(), responses=responses)

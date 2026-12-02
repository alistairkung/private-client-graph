"""The Source-only inputs and authority commitments for retained recovery."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from private_client_graph.extraction.evidence_recovery import (
    CURRENT_RECOVERY_PLANNING_VERSION, RecoveryFlag, RecoveryPlanningPacket, RecoveryPlanningVersion,
    RecoveryReassessmentPacket, RecoveryReassessmentVersion,
)
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.models.source import Source

from .provider import (
    RECOVERY_INPUT_LIMIT, RECOVERY_OUTPUT_LIMIT, REFLECTOR_BASE_URL, ModelRequest, ModelSettings, request_messages,
)
from .digests import value_digest


class RecoveryFlagCommitment(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    flag_id: str
    relationship_id: str
    planning_attempt_id: str
    reassessment_attempt_id: str
    planning_request_sha256: str


class RecoveryConditionCommitment(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    source_digest: str
    source_hashes: dict[str, str]
    state_digest: str | None
    candidates_digest: str | None
    reflection_request_digest: str | None
    reflection_receipt_digest: str | None
    reflection_decisions_digest: str | None
    inherited_status: str | None
    flags: tuple[RecoveryFlagCommitment, ...]


class RetainedRecoveryLineage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    version: Literal[1] = 1
    experiment_id: str
    run_id: str
    plan_digest: str
    discovery_run_id: str
    discovery_lineage_digest: str
    conditions: dict[str, RecoveryConditionCommitment]

    @property
    def flag_count(self) -> int:
        return sum(len(condition.flags) for condition in self.conditions.values())


@dataclass(frozen=True)
class RecoveryCondition:
    commitment: RecoveryConditionCommitment
    sources: list[Source]
    state: CanonicalState | None
    candidates: SourcedExtractionResult | None
    flags: tuple[RecoveryFlag, ...]
    inherited_error: str | None = None
    planning_version: RecoveryPlanningVersion = CURRENT_RECOVERY_PLANNING_VERSION
    reassessment_version: RecoveryReassessmentVersion = 2


@dataclass(frozen=True)
class RecoveryOrigin:
    lineage: RetainedRecoveryLineage
    conditions: dict[str, RecoveryCondition]


def ordered_source_digest(sources: list[Source]) -> str:
    return value_digest([source.model_dump(mode='json') for source in sources])


def planning_request(flag: RecoveryFlag, settings: ModelSettings, *,
                     version: RecoveryPlanningVersion = CURRENT_RECOVERY_PLANNING_VERSION) -> ModelRequest:
    return ModelRequest(stage='recovery_planning', source='', settings=settings,
                        recovery_planning=RecoveryPlanningPacket(flag=flag), recovery_planning_version=version)


def reassessment_request(packet: RecoveryReassessmentPacket, settings: ModelSettings, *,
                         version: RecoveryReassessmentVersion) -> ModelRequest:
    return ModelRequest(stage='recovery_reassessment', source='', settings=settings, recovery_reassessment=packet,
                        recovery_reassessment_version=version)


def request_digest(request: ModelRequest) -> str:
    return value_digest({'request': request.model_dump(mode='json'), 'messages': request_messages(request)})


def recovery_execution_commitment() -> dict:
    return {
        'version': 1, 'planning_attempts_per_flag': 1, 'reassessment_attempts_per_flag': 1,
        'input_token_limit': RECOVERY_INPUT_LIMIT, 'output_token_limit': RECOVERY_OUTPUT_LIMIT,
        'base_url': REFLECTOR_BASE_URL, 'response_format': 'json_object', 'max_retries': 0,
        'search': {'version': 1, 'hint_limit': 8, 'hint_characters': 160, 'context_characters': 400,
                   'window_characters': 960, 'passages_per_source': 3, 'passages_per_flag': 12},
        'publication_version': 1, 'order': 'observation_then_original_relationship_id',
    }

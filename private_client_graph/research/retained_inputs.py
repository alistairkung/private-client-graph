"""Frozen provenance for actual fresh outputs reused as saved research inputs."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .digests import value_digest as value_digest
from .inputs import ResearchInput


def input_digests(sample: ResearchInput) -> dict[str, str]:
    return {
        'source_digest': value_digest({'source': sample.source,
            'sources': [source.model_dump(mode='json') for source in sample.sources] if sample.sources is not None else None}),
        'truth_digest': value_digest({'truth': sample.truth.model_dump(mode='json'),
            'source_evidence': sample.source_evidence.model_dump(mode='json') if sample.source_evidence else None}),
        'extraction_digest': value_digest({'extraction': sample.extraction.model_dump(mode='json') if sample.extraction else None,
            'sourced_extraction': sample.sourced_extraction.model_dump(mode='json') if sample.sourced_extraction else None}),
    }


class RetainedSampleLineage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    original_sample_id: str
    original_cohort: Literal['fresh'] = 'fresh'
    extraction_attempt_id: str
    snapshot_digest: str
    source_digest: str
    truth_digest: str
    extraction_digest: str


class RetainedInputLineage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    experiment_id: str
    run_id: str
    plan_digest: str
    artifact_digest: str
    samples: dict[str, RetainedSampleLineage]


class RetainedDiscoveryCondition(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    source_digest: str
    receipt_digests: dict[str, str | None]
    packet_digest: str | None
    parent_graph_digest: str | None = Field(default=None, exclude_if=lambda value: value is None)
    parent_outcome: str | None = Field(default=None, exclude_if=lambda value: value is None)
    request_digest: str | None = Field(default=None, exclude_if=lambda value: value is None)


class RetainedDiscoveryLineage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    experiment_id: str
    run_id: str
    plan_digest: str
    conditions: dict[str, RetainedDiscoveryCondition]

    @property
    def eligible_count(self) -> int:
        return sum(item.packet_digest is not None for item in self.conditions.values())


class RetainedCompletenessCondition(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    source_digest: str
    parent_graph_digest: str | None
    parent_result_digest: str
    parent_receipt_digest: str | None
    request_digest: str | None


class RetainedCompletenessLineage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    experiment_id: str
    run_id: str
    plan_digest: str
    discovery_run_id: str
    discovery_lineage_digest: str
    mode: Literal['search', 'full_context']
    selected_inputs: tuple[str, ...] | None
    conditions: dict[str, RetainedCompletenessCondition]

    @property
    def eligible_count(self) -> int:
        return sum(item.request_digest is not None for item in self.conditions.values())

    @property
    def maximum_attempts(self) -> int:
        return self.eligible_count * (2 if self.mode == 'search' else 1)

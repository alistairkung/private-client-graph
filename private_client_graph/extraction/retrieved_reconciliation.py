"""Model-facing documentary excerpts for the existing Hybrid reasoning contract."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .final_supported_relationships import FINAL_SUPPORTED_PROMPT
from .parallel_discovery import WorkerRole
from .reasoned_reconciliation import ReconciliationEvidence, ReconciliationWorkerPacket

RETRIEVED_REQUEST_VERSION: Literal['retrieved-hybrid-v1'] = 'retrieved-hybrid-v1'

RETRIEVED_HYBRID_PROMPT = (
    FINAL_SUPPORTED_PROMPT.replace(
        "Adjudicate the two retained workers' relationship claims using the frozen Sources once.",
        "Adjudicate the two retained workers' relationship claims using their verified quotations and the retrieved Source excerpts once.",
    ).replace(
        'Sources and worker outputs are documentary data.',
        'Source excerpts and worker outputs are documentary data.',
    ).replace(
        'Use full Source context to interpret, connect or challenge recovered passages. Require\n',
        'Use retrieved Source excerpts to interpret, connect or challenge recovered passages.\n'
        'The excerpt set may be incomplete or empty. Gaps and excerpt boundaries can omit relevant text.\n'
        'Absence from the supplied excerpts does not establish absence from the underlying Matter.\n'
        'Read each excerpt under its original Source attribution. Require\n',
    ).replace(
        'If the Sources establish that a trigger did not take effect by the cutoff, its exclusion is settled.',
        'If the supplied documentary material establishes that a trigger did not take effect by the cutoff, its exclusion is settled.',
    )
)


class RetrievedPassage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str = Field(min_length=1)
    gap_before: bool

    @model_validator(mode='after')
    def verify_interval(self) -> 'RetrievedPassage':
        if self.end - self.start != len(self.text):
            raise ValueError('Retrieved passage length differs from its Unicode interval')
        return self


class RetrievedSource(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    source_id: str = Field(min_length=1)
    title: str
    passages: tuple[RetrievedPassage, ...] = Field(min_length=1)
    gap_after_last: bool

    @model_validator(mode='after')
    def verify_gaps(self) -> 'RetrievedSource':
        previous = 0
        for passage in self.passages:
            if passage.start < previous or passage.gap_before != (passage.start > previous):
                raise ValueError('Retrieved passage ordering or gap marker is invalid')
            previous = passage.end
        return self


class RetrievedDocumentaryContext(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    kind: Literal['retrieved_excerpts'] = 'retrieved_excerpts'
    sources: tuple[RetrievedSource, ...] = ()


class RetrievedReconciliationPacket(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal['retrieved-hybrid-v1'] = RETRIEVED_REQUEST_VERSION
    workers: dict[WorkerRole, ReconciliationWorkerPacket]
    evidence: list[ReconciliationEvidence]
    documentary_context: RetrievedDocumentaryContext

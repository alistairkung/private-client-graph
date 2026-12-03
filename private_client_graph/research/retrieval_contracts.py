"""Sealed treatment commitments stored inside the immutable Workbench Run manifest."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .digests import value_digest


class RetrievalBinding(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    operation: Literal['hybrid-documentary-retrieval-v1'] = 'hybrid-documentary-retrieval-v1'
    code_sha256: str
    policy: dict[str, str | int | float | bool]
    environment: dict[str, str]

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


class SelectedInterval(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    source_id: str
    start: int
    end: int


class RetrievalReceipt(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal[1] = 1
    run_id: str
    condition_id: str
    binding_sha256: str
    source_digest: str
    packet_digest: str | None
    disposition: Literal['upstream_unavailable', 'request_envelope_overflow', 'no_queries',
                         'no_matches', 'no_fit', 'selected', 'budget_limited']
    intervals: tuple[SelectedInterval, ...] = ()
    documentary_bytes: int = 0
    documentary_limit: int = 0
    rendered_request_bytes: int | None = None
    input_envelope: int | None = None
    query_sha256: str | None = None
    rankings_sha256: str | None = None
    assembly_sha256: str | None = None
    context_sha256: str | None = None
    request_sha256: str | None = None

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))

    @property
    def admits_attempt(self) -> bool:
        return self.request_sha256 is not None


class RetrievalCondition(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    receipt: RetrievalReceipt
    receipt_sha256: str


class FrozenRetrievalPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    binding: RetrievalBinding
    conditions: dict[str, RetrievalCondition]

    @property
    def maximum_attempts(self) -> int:
        return sum(row.receipt.admits_attempt for row in self.conditions.values())

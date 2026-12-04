"""Dense receipt extensions keep the sealed BM25 wire contract intact."""
from typing import Literal

from pydantic import model_validator

from .retrieval_contracts import FrozenRetrievalPlan, RetrievalBinding, RetrievalCondition, RetrievalReceipt

DENSE_OPERATION = 'hybrid-dense-documentary-retrieval-v1'


class DenseRetrievalBinding(RetrievalBinding):
    operation: Literal['hybrid-dense-documentary-retrieval-v1'] = DENSE_OPERATION  # type: ignore[assignment]


class DenseRetrievalReceipt(RetrievalReceipt):
    dense_version: Literal[1] = 1
    embeddings_sha256: str | None = None

    @model_validator(mode='after')
    def require_dense_commitments(self) -> 'DenseRetrievalReceipt':
        derives_context = self.disposition not in ('upstream_unavailable', 'request_envelope_overflow')
        if self.admits_attempt != derives_context or derives_context != bool(self.embeddings_sha256):
            raise ValueError('Dense receipt must commit to its embeddings and request for every derived context')
        return self


class DenseRetrievalCondition(RetrievalCondition):
    receipt: DenseRetrievalReceipt


class FrozenDenseRetrievalPlan(FrozenRetrievalPlan):
    binding: DenseRetrievalBinding
    conditions: dict[str, DenseRetrievalCondition]  # type: ignore[assignment]

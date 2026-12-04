"""Frozen Workbench commitments for one lexical–dense retrieval operation."""
from typing import Literal

from pydantic import model_validator

from .retrieval_contracts import FrozenRetrievalPlan, RetrievalBinding, RetrievalCondition, RetrievalReceipt

LEXICAL_DENSE_OPERATION = 'hybrid-lexical-dense-documentary-retrieval-v1'


class LexicalDenseRetrievalBinding(RetrievalBinding):
    operation: Literal['hybrid-lexical-dense-documentary-retrieval-v1'] = LEXICAL_DENSE_OPERATION  # type: ignore[assignment]


class LexicalDenseRetrievalReceipt(RetrievalReceipt):
    """The shared query and ranking fields commit alignment and exact rational fusion."""

    lexical_dense_version: Literal[1] = 1
    passage_inventory_sha256: str | None = None
    lexical_queries_sha256: str | None = None
    dense_queries_sha256: str | None = None
    embeddings_sha256: str | None = None
    lexical_rankings_sha256: str | None = None
    dense_rankings_sha256: str | None = None
    relationship_ranks_sha256: str | None = None

    @model_validator(mode='after')
    def require_retrieval_commitments(self) -> 'LexicalDenseRetrievalReceipt':
        commitments = (
            self.passage_inventory_sha256, self.lexical_queries_sha256, self.dense_queries_sha256,
            self.embeddings_sha256, self.lexical_rankings_sha256, self.dense_rankings_sha256,
            self.query_sha256, self.rankings_sha256, self.relationship_ranks_sha256, self.assembly_sha256,
            self.context_sha256, self.request_sha256, self.rendered_request_bytes, self.input_envelope,
        )
        derives_context = self.disposition not in ('upstream_unavailable', 'request_envelope_overflow')
        if any((value is not None) != derives_context for value in commitments):
            raise ValueError('Lexical–dense receipt commitments do not match its derivation disposition')
        if not derives_context and (self.intervals or self.documentary_bytes or self.documentary_limit):
            raise ValueError('Unavailable lexical–dense receipt cannot contain a derived context')
        return self


class LexicalDenseRetrievalCondition(RetrievalCondition):
    receipt: LexicalDenseRetrievalReceipt


class FrozenLexicalDenseRetrievalPlan(FrozenRetrievalPlan):
    binding: LexicalDenseRetrievalBinding
    conditions: dict[str, LexicalDenseRetrievalCondition]  # type: ignore[assignment]

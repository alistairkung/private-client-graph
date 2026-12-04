"""Versioned dense text projection and exhaustive rankings over frozen Source intervals."""
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket

from .digests import value_digest
from .reconciliation_queries import DocumentaryQuery, QueryOrigin, reconciliation_queries
from .retrieval import RankedPassage, lexical_tokens
from .source_passages import SourceInterval

ENCODING_VERSION = 'bge-documentary-encoding-v1'
QUERY_INSTRUCTION = 'Represent this sentence for searching relevant passages: '
DIMENSIONS = 384


@dataclass(frozen=True)
class DenseQuery(DocumentaryQuery):
    text: str

    @property
    def id(self) -> str:
        return value_digest((ENCODING_VERSION, self.text))


def dense_queries(packet: ReconciliationPacket) -> tuple[DenseQuery, ...]:
    """Recover the ordered text for each admitted origin before dense deduplication."""
    registered = {row.reference: row.supporting_text for row in packet.evidence}
    groups: dict[str, list[QueryOrigin]] = defaultdict(list)
    for lexical in reconciliation_queries(packet.workers, packet.evidence, lexical_tokens):
        for origin in lexical.origins:
            source, _, target = origin.relationship
            quotes = tuple(registered[key] for key in origin.quotations) if origin.family == 'finding' else ()
            text = QUERY_INSTRUCTION + '\n'.join((source, target, *quotes))
            groups[text].append(origin)
    queries = (DenseQuery((), tuple(origins), text) for text, origins in groups.items())
    return tuple(sorted(queries, key=lambda query: query.id))


def rank_passages(intervals: tuple[SourceInterval, ...], queries: npt.NDArray[np.float32],
                  passages: npt.NDArray[np.float32]) -> tuple[tuple[RankedPassage, ...], ...]:
    """Rank all finite cosines. Interval order already commits Source order and offsets."""
    if passages.shape != (len(intervals), DIMENSIONS) or len(set(intervals)) != len(intervals):
        raise ValueError('Dense embeddings must match the ordered unique Source intervals')
    scores = np.einsum('qd,pd->qp', _unit_rows(queries), _unit_rows(passages), optimize=False)
    if not np.isfinite(scores).all():
        raise ValueError('Dense ranking requires finite scores')
    return tuple(tuple(RankedPassage(intervals[index], float(row[index]))
                       for index in np.argsort(-row, kind='stable')) for row in scores)


def _unit_rows(rows: npt.NDArray[np.float32]) -> npt.NDArray[np.float64]:
    if rows.ndim != 2 or rows.shape[1] != DIMENSIONS or rows.dtype != np.float32 or not np.isfinite(rows).all():
        raise ValueError('Dense ranking requires finite 384-dimensional FP32 embeddings')
    values = rows.astype(np.float64)
    # Use a fixed single-threaded contraction independent of the BLAS thread pool.
    norms = np.sqrt(np.einsum('id,id->i', values, values, optimize=False))
    if (norms == 0).any():
        raise ValueError('Dense ranking cannot normalize an embedding with zero norm')
    return values / norms[:, None]

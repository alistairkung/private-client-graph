"""Versioned retrieval dependencies for verified, attributed Source spans."""
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from private_client_graph.extraction.evidence_recovery import RecoverySearchPlan
from private_client_graph.extraction.recovery_search import RecoverySearchRecord, scan_recovery_sources, verify_recovery_spans
from private_client_graph.models.source import Source


@dataclass(frozen=True)
class RetrievalTool:
    version: str
    retrieve: Callable[[RecoverySearchPlan, Sequence[Source]], RecoverySearchRecord]

    def search(self, plan: RecoverySearchPlan, sources: Sequence[Source]) -> RecoverySearchRecord:
        record = self.retrieve(plan.model_copy(deep=True), tuple(source.model_copy(deep=True) for source in sources))
        if record.flag_id != plan.flag_id:
            raise ValueError('Retrieved passages belong to a different relationship')
        verify_recovery_spans(record, sources)
        return record


LITERAL_SOURCE_TOOL = RetrievalTool('literal-source-search-v1', scan_recovery_sources)

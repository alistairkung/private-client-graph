"""Execute the source-exact U8 pair into private comparison storage."""
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

from private_client_graph.application.analysis_config import APPROVED_APPLICATION_PIPELINE_CONFIG
from private_client_graph.application.dense_analysis import PassageEncoder
from private_client_graph.application.dense_intake import DensePilot
from private_client_graph.application.dense_intake_contracts import DenseSnapshot
from private_client_graph.application.proposal_contracts import MatterIntakeMetadata
from private_client_graph.canonical_state import validate_canonical_state
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.source import Source
from private_client_graph.persistence import dense_jobs
from private_client_graph.pipeline import Pipeline
from private_client_graph.research.artifacts import write_json_once
from private_client_graph.research.digests import value_digest
from private_client_graph.research.evidence_stage import AGENT_OUTPUT_LIMIT
from private_client_graph.research.provider import ModelRequest, ModelSettings

from .u8_comparison_provider import ComparisonProvider, ComparisonRefused

SOURCE_DIGEST = '7d5d252d15fd8adf04fcb1417731ac43da7cb242a42da66ad4ea956746ab655a'
_SUBJECT = 'private-u8-comparison'


def require_u8_sources(sources: list[Source]) -> None:
    if len(sources) != 65 or value_digest([source.model_dump(mode='json') for source in sources]) != SOURCE_DIGEST:
        raise ComparisonRefused('The ordered U8 Sources differ from the authorized snapshot')


def run_pair(run_id: str, sources: list[Source], provider: ComparisonProvider,
             encoder: Callable[[], PassageEncoder], output: Path) -> dict:
    require_u8_sources(sources)
    start = monotonic()
    try:
        standard = _run_standard(sources, provider)
    except Exception as error:
        return _record(output, {'standard': 'unavailable', 'dense': 'not_started',
                                'failure': type(error).__name__})
    standard_seconds = monotonic() - start
    write_json_once(output / 'standard.json', standard.model_dump(mode='json'))

    start = monotonic()
    job = dense_jobs.enqueue(_SUBJECT, uuid5(NAMESPACE_URL, run_id), DenseSnapshot(
        metadata=MatterIntakeMetadata(external_reference=run_id, matter_title='Private U8 paired comparison'),
        sources=sources, comparison=True,
    ))
    runner = DensePilot(lambda: {_SUBJECT}, provider, encoder)
    with dense_jobs.supervise_worker() as acquired:
        if not acquired:
            raise ComparisonRefused('The isolated Dense worker is already active')
        runner.run_next()
    status = dense_jobs.get(job.id, _SUBJECT)
    if status is None or status.proposal_id is not None:
        raise ComparisonRefused('Unexpected Dense result destination')
    dense = dense_jobs.comparison_result(job.id, _SUBJECT)
    if dense is not None:
        require_u8_sources(dense.sources)
        write_json_once(output / 'dense.json', dense.model_dump(mode='json'))
    return _record(output, {'standard': 'succeeded', 'standard_seconds': standard_seconds,
                            'dense': status.status, 'dense_seconds': monotonic() - start,
                            'dense_stage': status.stage, 'failure': status.failure})


def _run_standard(sources: list[Source], provider: ComparisonProvider):
    def extract(frozen: list[Source]) -> SourcedExtractionResult:
        require_u8_sources(frozen)
        response = provider(ModelRequest(stage='extraction', source='', sources=frozen, settings=ModelSettings()),
                            max_output_tokens=AGENT_OUTPUT_LIMIT)
        return SourcedExtractionResult.model_validate(response.payload)
    state = Pipeline(APPROVED_APPLICATION_PIPELINE_CONFIG, source_extractor=extract).run_sources(sources).state
    require_u8_sources(state.sources)
    validate_canonical_state(state)
    return state


def _record(output: Path, outcome: dict) -> dict:
    write_json_once(output / 'outcome.json', outcome)
    return outcome

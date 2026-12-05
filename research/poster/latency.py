"""Separate reconstructed operational stages from the historical research clocks."""
import math
from pathlib import Path

from sources import Sources, complete_sum


RETRIEVAL_DIRS = {
    'bm25-hybrid-reconciliation': 'retrieval-timings',
    'dense-hybrid-reconciliation': 'dense-timings',
    'lexical-dense-hybrid-reconciliation': 'lexical-dense-timings',
}
STAGES = ('extraction', 'name_resolution', 'parallel_discovery', 'retrieval',
          'reconciliation', 'reflection', 'local_graph')


def reconstruct(graph: dict, architecture: str, bundle: Path, sources: Sources) -> dict:
    """Compose one pipeline per retained input, with paired worker elapsed time."""
    own = graph['incremental']['provider_seconds']
    judge = graph.get('evidence_assessment') or {}
    research_seconds = judge.get('provider_seconds')
    if judge.get('attempts'):
        own = None if own is None or research_seconds is None else own - research_seconds

    stages = dict.fromkeys(STAGES, 0.0)
    if graph.get('discovery') or graph.get('reconciliation') or graph.get('reflection'):
        stages['parallel_discovery'] = graph.get('parallel_pair_seconds')
    elif graph.get('inherited_extraction'):
        stages['extraction'] = graph['inherited_extraction']['provider_seconds']
    else:
        stages['extraction'] = own
    if graph.get('reconciliation'):
        stages['reconciliation'] = graph['reconciliation']['provider_seconds']
    elif graph.get('reflection'):
        stages['reflection'] = graph['reflection']['provider_seconds']
    elif graph.get('inherited_extraction'):
        stages['name_resolution'] = own

    before_retrieval = graph['full_pipeline_seconds']
    elapsed_provider = complete_sum(stages.values())
    if judge.get('attempts'):
        before_retrieval = (None if before_retrieval is None or research_seconds is None
                            else before_retrieval - research_seconds)
    stages['local_graph'] = _local_component(before_retrieval, elapsed_provider)

    records, overhead, startup = _retrieval(architecture, bundle, sources)
    stage = graph.get('reconciliation')
    if architecture in RETRIEVAL_DIRS:
        # Dense and RRF also measure attempted Conditions with no provider slot
        # when derivation produced work. BM25 records the admitted paths only.
        expected = stage['attempts']
        stages['retrieval'] = sum(records.values()) if len(records) >= expected else None
    return {
        'basis': 'reconstructed operational stage sum',
        'scope': 'all 35 attempted roster slots including Benchmark v4 U8 and failures',
        'seconds': complete_sum(stages.values()), 'stages': stages,
        'canonical_full_pipeline_seconds_as_retained': graph['full_pipeline_seconds'],
        'observed_end_to_end_seconds': None,
        'native_judge_provider_seconds': research_seconds,
        'retrieval_records': len(records), 'retrieval_seconds_by_sample': records,
        'research_retrieval_phase_wall_seconds': overhead,
        'encoder_session_startup_samples': startup,
    }


def _local_component(total, provider):
    if total is None or provider is None:
        return None
    if total < provider and not math.isclose(total, provider, abs_tol=1e-8):
        raise ValueError(f'Retained pipeline seconds are smaller than the provider components: {total}, {provider}')
    return max(0.0, total - provider)


def _retrieval(architecture: str, bundle: Path, sources: Sources) -> tuple[dict, dict, list]:
    directory = RETRIEVAL_DIRS.get(architecture)
    if directory is None:
        return {}, {}, []
    records = {}
    overhead: dict[str, list[float]] = {}
    startup: dict[tuple, dict] = {}
    for path in sorted((bundle / directory).glob('*.json')):
        row = sources.read(path)
        phase = row.get('phase')
        startup_observation = row.get('encoder_session_startup')
        if startup_observation:
            # The same process startup is repeated in its Condition sidecars.
            process = row['process_id']
            key = (process, *sorted(startup_observation.items()))
            startup.setdefault(key, {'process_id': process, 'seconds_by_stage': startup_observation})
        if phase is None:
            records[path.stem.removesuffix('_fresh_01')] = sum(row.values())
        elif phase == 'pre_dispatch_verification':
            for sample_id, timing in row['conditions'].items():
                if sample_id in records:
                    raise ValueError(f'Multiple pre-dispatch timing samples for {bundle.name}/{sample_id}')
                # verification_seconds wraps the same work and would double count it.
                records[sample_id] = sum(value for name, value in timing.items()
                                         if name.endswith('_seconds') and name != 'verification_seconds')
        else:
            overhead.setdefault(phase, []).append(row['wall_seconds'])
    return records, overhead, list(startup.values())


def hybrid_child_timing(parent: dict, receipts: dict) -> dict:
    provider_seconds = sum(row['provider_seconds'] for row in receipts.values())
    return {
        'basis': 'partial matched-parent reconstruction',
        'scope': 'all 35 attempted roster slots including Benchmark v4 U8 and failures',
        'seconds': None, 'observed_end_to_end_seconds': None,
        'measured_parent_seconds': parent['seconds'],
        'child_provider_seconds': provider_seconds,
        'stages': {**parent['stages'], 'reflection': provider_seconds},
        'missing_component': 'child graph finalization',
    }

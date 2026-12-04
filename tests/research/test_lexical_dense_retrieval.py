from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest

from private_client_graph.extraction.parallel_discovery import (
    DocumentaryFinding,
    FindingQuotation,
    WorkerOutput,
)
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models.source import Source
from private_client_graph.research import lexical_dense_run
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin
from private_client_graph.research.dense_encoder import ASSET_DIRECTORY, DenseEncoder, EncoderStartup
from private_client_graph.research.dense_retrieval import dense_queries
from private_client_graph.research.digests import value_digest
from private_client_graph.research.lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from private_client_graph.research.lexical_dense_retrieval import align_queries, fuse_rankings
from private_client_graph.research.lexical_dense_run import (
    capture_verification_timings,
    freeze_lexical_dense_retrieval,
    trusted_lexical_dense_binding,
    verify_lexical_dense_condition,
)
from private_client_graph.research.provider import ModelSettings, model_request_digest
from private_client_graph.research.reconciliation_queries import reconciliation_queries
from private_client_graph.research.retained_inputs import RetainedDiscoveryCondition, RetainedDiscoveryLineage
from private_client_graph.research.retrieval import RankedPassage, lexical_tokens
from private_client_graph.research.retrieved_context_strategy import INPUT_CAPACITY
from private_client_graph.research.source_passages import SourceInterval


def _collision_packet():
    source = Source(id='deed', title='Deed TR-42', text='Anne replaced Rose. Rose replaced Anne.')
    findings = [
        DocumentaryFinding(
            source_name='Anne', target_name='Elm', relationship_type=relationship, kind='condition',
            explanation='Worker commentary',
            quotations=[FindingQuotation(source_id='deed', supporting_text=quote)],
        )
        for quote, relationship in (
            ('Anne replaced Rose.', 'trustee_of'), ('Rose replaced Anne.', 'beneficiary_of'),
        )
    ]
    worker = WorkerOutput(relationships=[], findings=findings)
    return build_reconciliation_packet([source], {'graph_worker': worker, 'evidence_worker': worker})


def test_align_queries_reuses_lexical_collisions_and_preserves_every_full_origin():
    packet = _collision_packet()
    lexical = reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)
    dense = dense_queries(packet)

    pairs = align_queries(lexical, dense)

    assert len(pairs) == 3
    assert len({pair.lexical_id for pair in pairs}) == 2
    assert len({pair.dense_id for pair in pairs}) == 3
    assert [(pair.lexical_id, pair.dense_id) for pair in pairs] == sorted(
        (pair.lexical_id, pair.dense_id) for pair in pairs
    )
    endpoint = next(pair for pair in pairs if pair.origins[0].family == 'endpoint')
    assert endpoint.origins == next(query.origins for query in lexical if query.id == endpoint.lexical_id)
    assert {origin.relationship for origin in endpoint.origins} == {
        ('Anne', 'trustee_of', 'Elm'), ('Anne', 'beneficiary_of', 'Elm'),
    }
    findings = [pair for pair in pairs if pair.origins[0].family == 'finding']
    assert findings[0].lexical_id == findings[1].lexical_id
    assert all(pair.origins == next(query.origins for query in dense if query.id == pair.dense_id) for pair in findings)
    assert [len(pair.origins) for pair in findings] == [2, 2]


@pytest.mark.parametrize('change', ['omit', 'duplicate', 'alter'])
def test_align_queries_rejects_inexact_full_origin_coverage(change):
    packet = _collision_packet()
    lexical = reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)
    dense = dense_queries(packet)
    first, *rest = dense
    orig, *origins = first.origins
    if change == 'duplicate':
        origins.extend((orig, orig))
    elif change == 'alter':
        origins.append(replace(orig, source_ids=('different',)))

    with pytest.raises(ValueError, match='origin'):
        align_queries(lexical, (replace(first, origins=tuple(origins)), *rest))


def _fusion_fixture():
    packet = _collision_packet()
    lexical = reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)
    pairs = align_queries(lexical, dense_queries(packet))
    intervals = tuple(SourceInterval(source, 0, 5) for source in ('z', 'b', 'a', 'd'))
    a, b, c, d = intervals
    lexical_hits = (RankedPassage(b, 9.0), RankedPassage(a, 8.0))
    dense_hits = tuple(RankedPassage(span, score) for span, score in zip(
        (a, b, c, d), (1.0, 0.5, 0.0, -0.5), strict=True,
    ))
    return pairs, intervals, lexical_hits, dense_hits


def test_fusion_uses_one_exact_vote_per_backend_and_frozen_source_order():
    pairs, intervals, lexical_hits, dense_hits = _fusion_fixture()
    fused = fuse_rankings(
        pairs, intervals, {pair.lexical_id: lexical_hits for pair in pairs},
        {pair.dense_id: dense_hits for pair in pairs},
    )

    for row, pair in zip(fused, pairs, strict=True):
        assert row.as_ranked_query().query == pair
        assert tuple(hit.interval for hit in row.as_ranked_query().passages) == intervals
        assert tuple(hit.score for hit in row.passages) == (
            Fraction(123, 3782), Fraction(123, 3782), Fraction(1, 63), Fraction(1, 64),
        )


@pytest.mark.parametrize('case', ['duplicate', 'unexpected', 'incomplete', 'missing'])
def test_fusion_rejects_invalid_native_rankings(case):
    pairs, intervals, lexical_hits, dense_hits = _fusion_fixture()
    lexical = {pair.lexical_id: lexical_hits for pair in pairs}
    dense = {pair.dense_id: dense_hits for pair in pairs}
    first = pairs[0]
    if case == 'duplicate':
        lexical[first.lexical_id] += lexical_hits[:1]
    if case == 'unexpected':
        lexical[first.lexical_id] += (RankedPassage(SourceInterval('unknown', 0, 5), 1.0),)
    if case == 'incomplete':
        dense[first.dense_id] = dense_hits[:-1]
    if case == 'missing':
        del lexical[first.lexical_id]

    with pytest.raises(ValueError, match='ranking'):
        fuse_rankings(pairs, intervals, lexical, dense)


def test_empty_lexical_ranking_preserves_the_full_dense_order():
    pairs, intervals, _, dense_hits = _fusion_fixture()
    lexical = {pair.lexical_id: () for pair in pairs}
    dense = {pair.dense_id: tuple(reversed(dense_hits)) for pair in pairs}

    fused = fuse_rankings(pairs, intervals, lexical, dense)

    assert all(tuple(hit.interval for hit in row.passages) == tuple(reversed(intervals)) for row in fused)


@pytest.fixture
def fixture_encoder(monkeypatch):
    class Tokenizer:
        def encode_batch(self, inputs, *, add_special_tokens):
            assert add_special_tokens
            return [
                SimpleNamespace(ids=[101, len(text), 102], attention_mask=[1, 1, 1], type_ids=[0, 0, 0])
                for text in inputs
            ]

    class Session:
        reverse_tail = False

        def run(self, output_names, input_feed):
            assert output_names == ['last_hidden_state']
            ids = input_feed['input_ids']
            vectors = np.zeros((*ids.shape, 384), dtype=np.float32)
            vectors[:, 0, 0] = 1
            lengths = ids[:, 1].copy()
            if self.reverse_tail:
                lengths = np.where(lengths == 1200, 1201, np.where(lengths == 1201, 1200, lengths))
            vectors[:, 0, 1] = lengths / 50
            return [vectors]

    session = Session()
    encoder = DenseEncoder(Tokenizer(), session, {}, EncoderStartup(0, 0, 0))
    monkeypatch.setattr(lexical_dense_run, 'trusted_encoder', lambda: encoder)
    return session


def _origin(packet):
    source_digest = value_digest({
        'source': packet.sources[0].text if packet.sources else '',
        'sources': [source.model_dump(mode='json') for source in packet.sources],
    })
    return DiscoveryOrigin(
        lineage=RetainedDiscoveryLineage(experiment_id='parent', run_id='discovery', plan_digest='lineage', conditions={
            'X001': RetainedDiscoveryCondition(source_digest=source_digest, receipt_digests={},
                                             packet_digest=value_digest(packet.model_dump(mode='json'))),
            'X002': RetainedDiscoveryCondition(source_digest=source_digest, receipt_digests={}, packet_digest=None),
        }),
        packets={'X001_fresh_01': packet}, unavailable={}, worker_attempt_ids={}, attempts=[], pricing=None,
    )


def test_freeze_rederive_retains_mandatory_worker_evidence_and_no_derivation_states(fixture_encoder):
    packet = _collision_packet()
    origin = _origin(packet)
    settings = ModelSettings()
    timings = {}
    frozen = freeze_lexical_dense_retrieval('run', origin, settings, timings)
    assert FrozenLexicalDenseRetrievalPlan.model_validate_json(frozen.model_dump_json()) == frozen
    with capture_verification_timings() as observed:
        result = verify_lexical_dense_condition(frozen, 'run', 'X001', origin.lineage.conditions['X001'], packet, settings)
    assert result.receipt == frozen.conditions['X001'].receipt
    assert result.trace is not None
    assert result.receipt.rankings_sha256 == value_digest([
        (row.query.id, [({'source_id': 'deed', 'start': 0, 'end': len(packet.sources[0].text)}, [2, 61])])
        for row in result.trace.rankings
    ])
    assert result.prepared is not None
    request = result.prepared.request
    assert request.retrieved_reconciliation is not None
    assert request.retrieved_reconciliation.evidence == packet.evidence
    assert request.retrieved_reconciliation.workers == packet.workers
    assert result.prepared.authoritative_sources == tuple(packet.sources)
    assert result.receipt.request_sha256 == model_request_digest(request)
    assert result.receipt.documentary_bytes <= result.receipt.documentary_limit
    assert timings['X001'].matrix_builds == 1
    assert timings['X001'].matrix_reuses == 2
    assert observed['X001'].verification_seconds > 0
    assert frozen.maximum_attempts == 1

    unavailable = verify_lexical_dense_condition(frozen, 'run', 'X002', origin.lineage.conditions['X002'], None, settings)
    assert unavailable.receipt.disposition == 'upstream_unavailable'
    assert unavailable.receipt.lexical_rankings_sha256 is None
    assert unavailable.prepared is None


def test_changed_dense_order_with_identical_selected_excerpts_fails_verification(fixture_encoder):
    fixture = _collision_packet()
    packet = fixture.model_copy(update={'sources': [
        *fixture.sources,
        Source(id='tail-a', title='Archive A', text='X' * 1200),
        Source(id='tail-b', title='Archive B', text='Y' * 1201),
    ]})
    origin = _origin(packet)
    settings = ModelSettings()
    original = freeze_lexical_dense_retrieval('run', origin, settings)
    fixture_encoder.reverse_tail = True
    substituted = freeze_lexical_dense_retrieval('run', origin, settings)
    before = original.conditions['X001'].receipt
    after = substituted.conditions['X001'].receipt

    assert [interval.source_id for interval in before.intervals] == ['deed']
    assert before.intervals == after.intervals
    assert before.request_sha256 == after.request_sha256
    assert before.lexical_rankings_sha256 == after.lexical_rankings_sha256
    assert before.dense_rankings_sha256 != after.dense_rankings_sha256
    assert before.rankings_sha256 != after.rankings_sha256
    with pytest.raises(ValueError, match='receipt differs'):
        verify_lexical_dense_condition(original, 'run', 'X001', origin.lineage.conditions['X001'], packet, settings)


@pytest.mark.parametrize('commitment', ['query_sha256', 'rankings_sha256', 'request_sha256'])
def test_verify_rejects_resealed_alignment_fusion_and_request_commitments(fixture_encoder, commitment):
    packet = _collision_packet()
    origin = _origin(packet)
    settings = ModelSettings()
    original = freeze_lexical_dense_retrieval('run', origin, settings)
    row = original.conditions['X001']
    changed = row.receipt.model_copy(update={commitment: '0' * 64})
    substituted = original.model_copy(update={'conditions': {
        **original.conditions,
        'X001': row.model_copy(update={'receipt': changed, 'receipt_sha256': changed.digest}),
    }})

    with pytest.raises(ValueError, match='receipt differs'):
        verify_lexical_dense_condition(substituted, 'run', 'X001', origin.lineage.conditions['X001'], packet, settings)


def test_binding_rejects_same_version_bm25_outside_its_verified_installation(fixture_encoder, monkeypatch, tmp_path):
    import bm25s

    shadow = tmp_path / 'bm25s' / '__init__.py'
    shadow.parent.mkdir()
    shadow.write_text(f'__version__ = {bm25s.__version__!r}')
    monkeypatch.setattr(bm25s, '__file__', str(shadow))

    with pytest.raises(ValueError, match='outside the verified wheel'):
        trusted_lexical_dense_binding()


def test_binding_rejects_changed_bm25_code_even_with_updated_installation_metadata(
    fixture_encoder, monkeypatch, tmp_path,
):
    from base64 import urlsafe_b64encode
    from hashlib import sha256
    from importlib.metadata import distribution
    from pathlib import Path
    from shutil import copytree

    import bm25s

    installed = distribution('bm25s')
    package = Path(bm25s.__file__).parent
    record = next(item for item in installed.files if item.name == 'RECORD')
    metadata = Path(str(installed.locate_file(record))).parent
    copytree(package, tmp_path / package.name)
    copytree(metadata, tmp_path / metadata.name)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(bm25s, '__file__', str(tmp_path / 'bm25s/__init__.py'))
    trusted_lexical_dense_binding()

    implementation = tmp_path / 'bm25s/scoring.py'
    changed = implementation.read_bytes() + b'\n# Substituted at the same version\n'
    implementation.write_bytes(changed)
    digest = urlsafe_b64encode(sha256(changed).digest()).decode().rstrip('=')
    copied_record = tmp_path / str(record)
    lines = [f'bm25s/scoring.py,sha256={digest},{len(changed)}' if line.startswith('bm25s/scoring.py,') else line
             for line in copied_record.read_text().splitlines()]
    copied_record.write_text('\n'.join(lines) + '\n')

    with pytest.raises(ValueError, match='differs from the pinned wheel files'):
        trusted_lexical_dense_binding()


def test_binding_rejects_changed_dense_asset_under_pinned_name(monkeypatch, tmp_path):
    pytest.importorskip('onnxruntime')
    pytest.importorskip('tokenizers')

    (tmp_path / 'model.onnx').write_bytes(b'not the pinned model')
    (tmp_path / 'tokenizer.json').write_text('{}')
    monkeypatch.setenv(ASSET_DIRECTORY, str(tmp_path))

    with pytest.raises(ValueError, match='Dense model asset hash differs'):
        trusted_lexical_dense_binding()


@pytest.mark.parametrize('disposition', ['no_queries', 'no_matches', 'no_fit', 'request_envelope_overflow'])
def test_freeze_distinguishes_empty_rankings_from_unavailable_context(fixture_encoder, disposition):
    if disposition == 'no_fit':
        packet = _collision_packet()
    else:
        source = Source(id='deed', title='Deed', text='' if disposition == 'no_matches' else 'Anne signed.')
        findings = [] if disposition == 'no_queries' else [DocumentaryFinding(
            source_name='Anne', target_name='Elm', relationship_type='trustee_of', kind='condition',
            explanation='x' * INPUT_CAPACITY if disposition == 'request_envelope_overflow' else 'Worker finding',
            quotations=[FindingQuotation(source_id=source.id, supporting_text='Anne signed.')],
        )]
        worker = WorkerOutput(relationships=[], findings=findings)
        packet = build_reconciliation_packet([source], {'graph_worker': worker, 'evidence_worker': worker})
    origin = _origin(packet)
    settings = ModelSettings()
    frozen = freeze_lexical_dense_retrieval('run', origin, settings)
    result = verify_lexical_dense_condition(frozen, 'run', 'X001', origin.lineage.conditions['X001'], packet, settings)

    assert result.receipt.disposition == disposition
    assert result.receipt.intervals == ()
    if disposition == 'request_envelope_overflow':
        assert result.prepared is None
        assert result.receipt.lexical_rankings_sha256 is None
        assert result.receipt.dense_rankings_sha256 is None
    else:
        assert result.prepared is not None
        request = result.prepared.request.retrieved_reconciliation
        assert request is not None
        assert request.workers == packet.workers
        assert request.evidence == packet.evidence
        assert request.documentary_context.sources == ()
        assert result.receipt.lexical_rankings_sha256
        assert result.receipt.dense_rankings_sha256

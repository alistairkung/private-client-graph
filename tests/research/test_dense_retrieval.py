import numpy as np
import pytest

from private_client_graph.extraction.parallel_discovery import DocumentaryFinding, FindingQuotation, WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models.source import Source
from private_client_graph.research.reconciliation_queries import reconciliation_queries
from private_client_graph.research.retrieval import lexical_tokens
from private_client_graph.research.source_passages import SourceInterval


def test_dense_queries_preserve_verbatim_seeds_and_every_lexical_origin():
    from private_client_graph.research.dense_retrieval import dense_queries

    sources = [Source(id='deed', title='Metadata', text='Anne replaced Rose. Rose replaced Anne.')]
    findings = [DocumentaryFinding(source_name='Anne', target_name='Elm', relationship_type='trustee_of',
                kind='condition', explanation='Worker commentary',
                quotations=[FindingQuotation(source_id='deed', supporting_text=quote)])
                for quote in ('Anne replaced Rose.', 'Rose replaced Anne.')]
    worker = WorkerOutput(relationships=[], findings=findings)
    packet = build_reconciliation_packet(sources, {'graph_worker': worker, 'evidence_worker': worker})
    lexical = reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)
    dense = dense_queries(packet)
    prompt = 'Represent this sentence for searching relevant passages: Anne\nElm'
    by_text = {query.text: query for query in dense}

    assert set(by_text) == {prompt, prompt + '\nAnne replaced Rose.', prompt + '\nRose replaced Anne.'}
    assert len(lexical) == 2
    assert [len(by_text[text].origins) for text in (prompt, prompt + '\nAnne replaced Rose.')] == [4, 2]
    assert {origin for query in dense for origin in query.origins} == {origin for query in lexical for origin in query.origins}
    assert len({query.id for query in dense}) == 3
    assert tuple(query.id for query in dense) == tuple(sorted(query.id for query in dense))
    assert dense == dense_queries(packet.model_copy(deep=True))
    assert lexical == reconciliation_queries(packet.workers, packet.evidence, lexical_tokens)


def test_dense_ranks_every_passage_with_exact_signed_scores_and_stable_ties():
    from private_client_graph.research.dense_retrieval import rank_passages

    intervals = (SourceInterval('b', 0, 2), SourceInterval('b', 9, 14),
                 SourceInterval('a', 0, 3), SourceInterval('z', 0, 1))
    queries = np.zeros((1, 384), dtype=np.float32)
    queries[0, 0] = 3
    passages = np.zeros((4, 384), dtype=np.float32)
    passages[:, :2] = [(0, 6), (4, 0), (2, 0), (-8, 0)]

    hits, = rank_passages(intervals, queries, passages)
    assert [hit.interval for hit in hits] == [intervals[i] for i in (1, 2, 0, 3)]
    assert [hit.score.hex() for hit in hits] == ['0x1.0000000000000p+0'] * 2 + ['0x0.0p+0', '-0x1.0000000000000p+0']
    assert rank_passages((), queries, passages[:0]) == ((),)
    assert rank_passages(intervals, queries[:0], passages) == ()


@pytest.mark.parametrize('invalid', [float('nan'), float('inf'), 0.0])
def test_dense_rank_refuses_invalid_embeddings(invalid):
    from private_client_graph.research.dense_retrieval import rank_passages

    rows = np.zeros((1, 384), dtype=np.float32)
    rows[0, 0] = 1
    invalid_row = rows.copy()
    invalid_row[0, 0] = invalid
    with pytest.raises(ValueError, match='finite|zero norm'):
        rank_passages((SourceInterval('deed', 0, 1),), rows, invalid_row)


def test_dense_preflight_reports_every_overlength_source_and_query():
    from private_client_graph.research.dense_encoder import DenseEncoder, EncoderStartup
    from private_client_graph.research.dense_retrieval import QUERY_INSTRUCTION
    from private_client_graph.research.dense_run import dense_inputs, require_input_lengths

    source = Source(id='near-limit', title='Fixture', text='word ' * 255 + '!' * 257)
    worker = WorkerOutput(relationships=[], findings=[DocumentaryFinding(source_name='Anne', target_name='Elm',
        relationship_type='trustee_of', kind='condition', explanation='worker metadata',
        quotations=[FindingQuotation(source_id=source.id, supporting_text=source.text)])])
    packet = build_reconciliation_packet([source], {'graph_worker': worker, 'evidence_worker': worker})
    empty = WorkerOutput(relationships=[], findings=[])
    fitting = build_reconciliation_packet([Source(id='fits', title='Fixture', text='!' * 510)],
                                          {'graph_worker': empty, 'evidence_worker': empty})
    encoder = DenseEncoder(_FixtureTokenizer(), _FixtureSession(), {}, EncoderStartup(0, 0, 0))
    fits = dense_inputs(fitting)
    assert encoder.token_lengths(fits.passages) == (512,)
    require_input_lengths(encoder, {'fits': fits})
    oversized = dense_inputs(packet)
    assert any(query.text.startswith(QUERY_INSTRUCTION) for query in oversized.queries)
    with pytest.raises(ValueError) as error:
        require_input_lengths(encoder, {'fits': fits, 'first': oversized, 'second': oversized})
    assert 'first near-limit[0:1532]: 514 tokens' in str(error.value)
    assert 'second near-limit[0:1532]: 514 tokens' in str(error.value)
    assert str(error.value).count('query ') == 2
    assert encoder.token_lengths(('!' * 511,)) == (513,)


def test_dense_encoder_keeps_last_partial_batch_and_right_pads_only_to_batch_width():
    from private_client_graph.research.dense_encoder import DenseEncoder, EncoderStartup

    session = _FixtureSession()
    encoder = DenseEncoder(_FixtureTokenizer(), session, {}, EncoderStartup(0, 0, 0))
    embeddings = encoder.encode(tuple('!' * size for size in range(1, 10))).vectors
    assert embeddings.shape == (9, 384)
    assert embeddings[:, 0].tolist() == list(range(3, 12))
    assert session.shapes == [(8, 10), (1, 11)]
    with pytest.raises(ValueError, match='513 tokens'):
        encoder.encode(('!' * 511,))


def test_dense_asset_identity_depends_on_verified_bytes(tmp_path):
    from hashlib import sha256

    from private_client_graph.research.dense_encoder import verify_asset

    content = b'verified asset'
    path = tmp_path / 'tokenizer.json'
    path.write_bytes(content)
    expected = sha256(content).hexdigest()
    assert verify_asset(path, expected) == content

    path.write_bytes(b'substituted asset')
    with pytest.raises(ValueError, match='asset hash differs'):
        verify_asset(path, expected)


class _FixtureInput:
    def __init__(self, text):
        self.ids = [101] + [1] * (text.count('!') + len(text.replace('!', ' ').split())) + [102]
        self.attention_mask = [1] * len(self.ids)
        self.type_ids = [0] * len(self.ids)


class _FixtureTokenizer:
    def encode_batch(self, inputs, *, add_special_tokens):
        assert add_special_tokens
        return [_FixtureInput(text) for text in inputs]


class _FixtureSession:
    def __init__(self):
        self.shapes = []

    def run(self, outputs, inputs):
        assert outputs == ['last_hidden_state']
        mask = inputs['attention_mask']
        self.shapes.append(mask.shape)
        states = np.zeros((*mask.shape, 384), dtype=np.float32)
        states[:, 0, 0] = mask.sum(axis=1)
        return [states]

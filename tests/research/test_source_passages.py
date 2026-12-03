from private_client_graph.models.source import Source


def test_chunker_preserves_short_sources_and_splits_oversized_sources_at_structural_boundaries():
    from private_client_graph.research.source_passages import SourceChunker

    opening = ' \té a b c\r\n\r\n'
    ending = 'd e f g h i  '
    short = Source(id='note', title='Note', text='\nKnown Evidence. ')
    long = Source(id='deed', title='Deed', text=opening + ending)

    passages = SourceChunker(capacity=6, overlap=2).chunk([short, long])

    assert [
        (passage.source_id, passage.start, passage.end)
        for passage in passages
    ] == [('note', 0, len(short.text)), ('deed', 0, len(opening)),
          ('deed', 6, 21), ('deed', 17, len(long.text))]
    assert [long.text[p.start:p.end] for p in passages[1:]] == [opening, 'b c\r\n\r\nd e f g ', 'f g h i  ']

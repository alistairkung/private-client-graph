from private_client_graph.models.source import Source
from private_client_graph.research.reconciliation_queries import DocumentaryQuery, QueryOrigin
from private_client_graph.research.retrieval import RankedPassage
from private_client_graph.research.source_passages import SourceInterval


def test_assembly_rotates_relationships_and_consolidates_exact_intervals_before_fit():
    from private_client_graph.research.reconciliation_context import RankedQuery, assemble_context

    sources = [Source(id='first', title='First', text='abcdefghij'),
               Source(id='second', title='Second', text='0123456789')]
    anne = QueryOrigin('endpoint', ('Anne', 'trustee_of', 'Trust'), 'graph_worker', 'g-c1', None, (), ())
    ben = QueryOrigin('endpoint', ('Ben', 'trustee_of', 'Trust'), 'graph_worker', 'g-c2', None, (), ())
    rankings = (
        RankedQuery(DocumentaryQuery(('anne',), (anne,)), (
            RankedPassage(SourceInterval('first', 0, 4), 4.0),
            RankedPassage(SourceInterval('first', 3, 6), 3.0),
            RankedPassage(SourceInterval('first', 8, 10), 2.0))),
        RankedQuery(DocumentaryQuery(('ben',), (ben,)), (
            RankedPassage(SourceInterval('first', 7, 10), 7.0),
            RankedPassage(SourceInterval('second', 1, 3), 3.0))),
    )
    fits = lambda context: sum(len(span.text) for source in context.sources for span in source.passages) <= 8

    result = assemble_context(sources, rankings, fits)

    first, second = result.context.sources
    assert [(p.start, p.end, p.text, p.gap_before) for p in first.passages] == [(0, 6, 'abcdef', False)]
    assert [(p.start, p.end, p.text, p.gap_before) for p in second.passages] == [(1, 3, '12', True)]
    assert first.gap_after_last and second.gap_after_last
    assert [(decision.relationship[0], decision.interval.source_id) for decision in result.decisions
            if decision.outcome == 'selected'] == [('Anne', 'first'), ('Ben', 'second'), ('Anne', 'first')]

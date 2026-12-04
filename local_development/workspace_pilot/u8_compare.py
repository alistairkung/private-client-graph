"""Compare one qualified local proposal with the frozen U8 graph and Evidence."""
import argparse
import json
from pathlib import Path

from private_client_graph.application.proposal_contracts import MatterProposalDetail
from private_client_graph.evaluation import evaluate_graph
from private_client_graph.research.benchmark_v4 import load_workload
from private_client_graph.research.benchmark_v4_scoring import _edge_citations

from .seed import require


def compare(custody: Path, proposal: MatterProposalDetail) -> dict:
    workload = load_workload(custody)
    reference = workload.consensus_state
    state = proposal.state
    if state is None or state.sources != reference.sources:
        raise ValueError('The local proposal did not retain the exact ordered frozen U8 Sources')
    observed = _edge_citations(state)
    expected = _edge_citations(reference)
    quality = evaluate_graph(proposal.proposed_graph, workload.inputs[-1].truth)
    return {
        'sources': len(state.sources),
        'graph_f1': quality.f1,
        'published_relationships': len(state.relationships),
        'reference_relationships': len(reference.relationships),
        'published_citations': len(observed),
        'matching_citations': len(observed & expected),
        'reference_citations': len(expected),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('custody', type=Path)
    parser.add_argument('proposal', type=Path)
    args = parser.parse_args()
    require(args.proposal.stat().st_mode & 0o077 == 0, 'Keep the local proposal outside shared custody')
    print(json.dumps(compare(args.custody, MatterProposalDetail.model_validate_json(args.proposal.read_bytes()))))


if __name__ == '__main__':
    main()

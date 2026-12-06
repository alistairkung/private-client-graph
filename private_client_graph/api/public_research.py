"""Anonymous, read-only delivery of the exact curated research publication."""
from fastapi import APIRouter, HTTPException, Response

from private_client_graph.application.public_showcase import read_showcase

router = APIRouter()


@router.get('/api/research-results')
@router.get('/api/research-results/download')
def retired_publication() -> None:
    raise HTTPException(410, 'See the read-only Research Workbench at /research-results.')


def _showcase() -> dict:
    try:
        return read_showcase()
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'Verified showcase results are not available yet.',
                            headers={'Cache-Control': 'no-store'}) from None


def _published_result(section: str, key: str) -> dict:
    result = _showcase()[section].get(key)
    if result is None:
        raise HTTPException(404, 'This result is not in the published showcase.')
    return result


@router.get('/api/research-results/showcase')
def showcase(response: Response):
    response.headers['Cache-Control'] = 'no-cache'
    snapshot = _showcase()
    return {key: snapshot[key] for key in ('workspace', 'runs', 'programme')}


@router.get('/api/research-results/showcase/evaluations/{run_id}')
def showcase_evaluation(run_id: str, response: Response):
    response.headers['Cache-Control'] = 'no-cache'
    return _published_result('evaluations', run_id)


@router.get('/api/research-results/showcase/graph-comparison')
def showcase_graph_comparison(left: str, right: str, response: Response):
    response.headers['Cache-Control'] = 'no-cache'
    return _published_result('graph_comparisons', f'{left}:{right}')


@router.get('/api/research-results/showcase/evidence-comparison')
def showcase_evidence_comparison(left: str, right: str, response: Response):
    response.headers['Cache-Control'] = 'no-cache'
    return _published_result('evidence_comparisons', f'{left}:{right}')

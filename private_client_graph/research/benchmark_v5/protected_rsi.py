"""Owner-side publication of approved RSI fixture graphs for native Evaluation."""
from pathlib import Path

from pydantic import Field, TypeAdapter

from private_client_graph.graph import build_canonical_state
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.contracts import Digest
from private_client_graph.rsi.execution import Observation

from .contracts import Admission, Contract, Key
from .snapshot import Snapshot, load_cases, verify_snapshot
from .storage import locked, private_root, put_record, read_record


class GraphPublication(Contract):
    admission: Digest
    snapshot: Digest
    observations: dict[Key, Observation] = Field(min_length=1)

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def publish_rsi_graph(root: Path, publication: GraphPublication, *, approved_digest: str) -> str:
    """Retain the exact graph publication checked against the upstream owner grant."""
    if publication.digest != approved_digest:
        raise ValueError('Protected RSI graphs require approval of the exact publication')
    root = private_root(root)
    snapshot = verify_snapshot(root, publication.snapshot)
    _graph_states(publication, snapshot, load_cases(root, snapshot))
    with locked(root / '.v5-rsi-graphs.lock'):
        put_record(_publication_path(root, approved_digest), publication.model_dump(mode='json'))
    return approved_digest


def load_rsi_graphs(root: Path, digest: str, snapshot: Snapshot,
                    cases: tuple[Admission, ...]) -> dict[str, CanonicalState]:
    path = _publication_path(root, digest)
    if not path.is_file():
        raise ValueError('An owner-approved RSI graph publication is required')
    publication = GraphPublication.model_validate(read_record(path))
    if publication.digest != digest:
        raise ValueError('Protected RSI graph publication differs from its approved digest')
    return _graph_states(publication, snapshot, cases)


def _publication_path(root: Path, digest: str) -> Path:
    namespace = root / 'v5-rsi-graphs'
    path = namespace / f'{TypeAdapter(Digest).validate_python(digest)}.json'
    if namespace.is_symlink() or path.is_symlink():
        raise ValueError('Protected RSI graph custody cannot contain symlinks')
    return path


def _graph_states(publication: GraphPublication, snapshot: Snapshot,
                  cases: tuple[Admission, ...]) -> dict[str, CanonicalState]:
    if publication.snapshot != snapshot.digest or snapshot.selection.purpose == 'untouched':
        raise ValueError('Protected RSI fixtures require the exact development snapshot')
    if set(publication.observations) != {case.case_id for case in cases}:
        raise ValueError('Protected RSI graphs must cover the exact frozen Case roster')
    states = {}
    for case in cases:
        observation = publication.observations[case.case_id]
        sources = list(case.reference.sources)
        source_digest = value_digest([source.model_dump(mode='json') for source in sources])
        if (observation.sources_sha256 != source_digest or observation.paid_calls
                or observation.provider_attempts or observation.expenditure_usd != 0):
            raise ValueError('Protected RSI graph receipt differs from the frozen Sources or fixture authority')
        if observation.outcome != 'scored' or observation.prediction is None:
            raise ValueError('Protected RSI fixtures require a delivered graph for every Case')
        states[case.case_id] = build_canonical_state(observation.prediction.relationships, sources=sources)
    return states

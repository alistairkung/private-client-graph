"""Owner-side publication of protected RSI graph observations for native Evaluation."""
from pathlib import Path

from pydantic import Field, TypeAdapter

from private_client_graph.graph import build_canonical_state
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.contracts import Digest
from private_client_graph.rsi.execution import Admission as RuntimeAdmission, Observation, Outcome

from .contracts import Admission, Contract, Key
from .fixed_development import FixedDevelopmentCase
from .snapshot import Snapshot, load_cases, verify_snapshot
from .storage import locked, private_root, put_record, read_record


class LiveGraphBinding(Contract):
    grant: Digest
    snapshot: Digest
    runtime: RuntimeAdmission
    operation: Key
    round_id: Key | None
    triggering_pair: Digest | None
    cases: tuple[Key, ...] = Field(min_length=1)
    calls_per_case: int = Field(gt=0)
    seconds: int = Field(gt=0)

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


class BaselineSourceClock(Contract):
    elapsed_seconds: int = Field(gt=0)
    final_reason_completion: Digest


class BaselineRecovery(Contract):
    """Owner-pinned provenance for a stopped, independently evaluated baseline."""

    source_root: Path
    destination_root: Path
    source_grant: Digest
    source_run: Key
    source_publication: Digest
    source_assessment: Digest
    source_receipts: Digest
    source_result: Digest
    source_terminal: Digest
    reused_judgments: int = Field(gt=0)
    payable_judgments: int = Field(ge=0)
    carried_judgments: int = Field(default=0, ge=0, exclude_if=lambda count: count == 0)
    source_clock: BaselineSourceClock | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def settled(self) -> bool:
        return self.payable_judgments == 0


class GraphPublication(Contract):
    admission: Digest
    snapshot: Digest
    observations: dict[Key, Observation] = Field(min_length=1)
    pair: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    live: LiveGraphBinding | None = Field(default=None, exclude_if=lambda value: value is None)
    baseline_recovery: BaselineRecovery | None = Field(default=None, exclude_if=lambda value: value is None)
    retained_baseline: Digest | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


class ProtectedPair(Contract):
    snapshot: Digest
    baseline: RuntimeAdmission
    treatment: RuntimeAdmission
    commitment: Digest

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def precommit_rsi_pair(root: Path, pair: ProtectedPair, *, owner_reference: str | None = None) -> str:
    root = private_root(root)
    snapshot = verify_snapshot(root, pair.snapshot, owner_reference=owner_reference)
    if snapshot.selection.purpose == 'untouched' and not owner_reference:
        raise ValueError('Untouched RSI Evaluation requires its owner custody')
    if pair.baseline.candidate == pair.treatment.candidate:
        raise ValueError('The protected pair requires distinct sealed architectures')
    with locked(root / '.v5-rsi-pairs.lock'):
        put_record(root / 'v5-rsi-pairs' / f'{pair.digest}.json', pair.model_dump(mode='json'))
    return pair.digest


def protected_pair(root: Path, publication: GraphPublication) -> ProtectedPair | None:
    if publication.pair is None:
        return None
    pair = read_protected_pair(root, publication.pair)
    if (pair.snapshot != publication.snapshot
            or publication.admission not in (runtime_digest(arm) for arm in (pair.baseline, pair.treatment))):
        raise ValueError('Protected graph does not belong to its precommitted pair')
    return pair


def read_protected_pair(root: Path, digest: str) -> ProtectedPair:
    identity = TypeAdapter(Digest).validate_python(digest)
    path = private_root(root) / 'v5-rsi-pairs' / f'{identity}.json'
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('The protected pair requires trusted custody')
    pair = ProtectedPair.model_validate(read_record(path))
    if pair.digest != identity:
        raise ValueError('Protected pair differs from its precommitted digest')
    return pair


def runtime_digest(admission: RuntimeAdmission) -> str:
    return value_digest(admission.model_dump(mode='json'))


def publish_rsi_graph(root: Path, publication: GraphPublication, *, approved_digest: str,
                      owner_reference: str | None = None) -> str:
    """Retain the exact graph publication checked against the upstream owner grant."""
    if publication.digest != approved_digest:
        raise ValueError('Protected RSI graphs require approval of the exact publication')
    root = private_root(root)
    snapshot = verify_snapshot(root, publication.snapshot, owner_reference=owner_reference)
    pair = protected_pair(root, publication)
    _graph_observations(root, publication, snapshot, load_cases(root, snapshot), pair=pair)
    with locked(root / '.v5-rsi-graphs.lock'):
        put_record(_publication_path(root, approved_digest), publication.model_dump(mode='json'))
    return approved_digest


def read_rsi_publication(root: Path, digest: str) -> GraphPublication:
    path = _publication_path(root, digest)
    if not path.is_file():
        raise ValueError('An owner-approved RSI graph publication is required')
    publication = GraphPublication.model_validate(read_record(path))
    if publication.digest != digest:
        raise ValueError('Protected RSI graph publication differs from its approved digest')
    return publication


def load_rsi_graphs(root: Path, digest: str, snapshot: Snapshot,
                    cases: tuple[Admission | FixedDevelopmentCase, ...]) -> dict[str, CanonicalState]:
    observations = load_rsi_graph_observations(root, digest, snapshot, cases)
    states = {case_id: state for case_id, (state, _) in observations.items() if state is not None}
    if len(states) != len(observations):
        raise ValueError('Protected graph loading requires a delivered graph for every Case')
    return states


def load_rsi_graph_observations(root: Path, digest: str, snapshot: Snapshot,
                                cases: tuple[Admission | FixedDevelopmentCase, ...]
                                ) -> dict[str, tuple[CanonicalState | None, Outcome]]:
    publication = read_rsi_publication(root, digest)
    return _graph_observations(root, publication, snapshot, cases, pair=protected_pair(root, publication))


def _publication_path(root: Path, digest: str) -> Path:
    namespace = root / 'v5-rsi-graphs'
    path = namespace / f'{TypeAdapter(Digest).validate_python(digest)}.json'
    if namespace.is_symlink() or path.is_symlink():
        raise ValueError('Protected RSI graph custody cannot contain symlinks')
    return path


def _graph_observations(root: Path, publication: GraphPublication, snapshot: Snapshot,
                        cases: tuple[Admission | FixedDevelopmentCase, ...], *, pair: ProtectedPair | None
                        ) -> dict[str, tuple[CanonicalState | None, Outcome]]:
    live = publication.live
    if (publication.snapshot != snapshot.digest or (snapshot.selection.purpose == 'untouched' and pair is None)
            or (live is not None and (pair is not None or snapshot.selection.purpose == 'untouched'))):
        raise ValueError('Protected RSI graphs require exact development custody or an owner-precommitted fixture pair')
    if set(publication.observations) != {case.case_id for case in cases}:
        raise ValueError('Protected RSI graphs must cover the exact frozen Case roster')
    if publication.baseline_recovery is not None:
        from private_client_graph.research.coordinator.rsi_baseline_recovery import verify_recovered_graphs

        verify_recovered_graphs(root, publication, snapshot)
    elif publication.retained_baseline is not None:
        from private_client_graph.research.coordinator.rsi_live_graphs import verify_retained_baseline

        verify_retained_baseline(root, publication, snapshot)
    elif live is not None:
        from private_client_graph.research.coordinator.rsi_live_graphs import verify_live_graph_receipts

        verify_live_graph_receipts(root, publication, snapshot)
    states = {}
    for case in cases:
        observation = publication.observations[case.case_id]
        sources = list(case.reference.sources)
        source_digest = value_digest([source.model_dump(mode='json') for source in sources])
        if observation.sources_sha256 != source_digest:
            raise ValueError('Protected RSI graph receipt differs from the frozen Sources')
        if live is None and (observation.paid_calls or observation.provider_attempts or observation.expenditure_usd != 0):
            raise ValueError('Protected RSI graph receipt differs from the frozen Sources or fixture authority')
        if live is None and (observation.outcome != 'scored' or observation.prediction is None):
            raise ValueError('Protected RSI fixtures require a delivered graph for every Case')
        prediction = observation.prediction
        if (observation.outcome == 'scored') != (prediction is not None):
            raise ValueError('Protected RSI graph outcome differs from the delivered prediction')
        state = build_canonical_state(prediction.relationships, sources=sources) if prediction is not None else None
        states[case.case_id] = (state, observation.outcome)
    return states

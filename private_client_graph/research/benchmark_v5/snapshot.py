"""Explicit immutable publication from independently admitted documentary histories."""
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from private_client_graph.research.retained_inputs import value_digest

from .case import _all_admissions, _case_released, _snapshot_release, admitted_cases, case_result, verify_case
from .contracts import Admission, CaseCriterion, Contract, Key, Text
from .qualification import criteria_results
from .storage import locked, private_root, put_record, read_record


class Portfolio(Contract):
    visibility: Literal['development', 'untouched']
    admissions: tuple[tuple[Key, str], ...]

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


class SnapshotSelection(Contract):
    case_ids: tuple[Key, ...] = ()
    portfolio_revision: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    eligibility: tuple[CaseCriterion, ...] = ()
    rationale: Text
    purpose: Literal['exploratory', 'targeted_diagnostic', 'untouched'] = 'exploratory'

    @model_validator(mode='after')
    def valid_selector(self):
        if bool(self.case_ids) == bool(self.portfolio_revision) or len(set(self.case_ids)) != len(self.case_ids):
            raise ValueError('Select distinct case IDs or one pinned portfolio')
        return self


class AnnotationWeight(Contract):
    numerator: int
    denominator: int


class Snapshot(Contract):
    version: Literal['pcg-v5-snapshot-v1'] = 'pcg-v5-snapshot-v1'
    scoring: Literal['pcg-v5-scoring-v1'] = 'pcg-v5-scoring-v1'
    selection: SnapshotSelection
    roster: tuple[tuple[Key, str], ...]
    weight: AnnotationWeight

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def pin_portfolio(root: Path, *, owner_reference: str | None = None) -> Portfolio:
    root = private_root(root)
    visibility: Literal['development', 'untouched'] = 'untouched' if owner_reference else 'development'
    with locked(root / '.v5-admission.lock'):
        rows = (list(_owned_untouched(root, owner_reference))
                if owner_reference else list(admitted_cases(root)))
        portfolio = Portfolio(visibility=visibility, admissions=tuple(_entry(item) for item in rows))
    _store(root / 'v5-portfolios' / f'{portfolio.digest}.json', portfolio)
    return portfolio


def publish_snapshot(root: Path, selection: SnapshotSelection, *, owner_reference: str | None = None) -> Snapshot:
    root = private_root(root)
    if selection.purpose == 'untouched' and not owner_reference:
        raise ValueError('Untouched publication requires owner authorization')
    with locked(root / '.v5-snapshot.lock'):
        snapshot = _resolve(root, selection, owner_reference=owner_reference)
        if selection.purpose == 'untouched':
            require_unexposed_snapshot(root, snapshot)
            put_record(root / 'v5-snapshot-owners' / f'{snapshot.digest}.json',
                       {'owner_reference': owner_reference})
        put_record(root / 'v5-snapshots' / f'{snapshot.digest}.json', snapshot.model_dump(mode='json'))
    return snapshot


def require_unexposed_snapshot(root: Path, snapshot: Snapshot) -> None:
    if (snapshot.selection.purpose == 'untouched'
            and any(_case_released(root, identity) for identity, _ in snapshot.roster)):
        raise ValueError('Previously released Cases cannot be used for untouched Evaluation')


def inspect_snapshot(root: Path, digest: str, *, owner_reference: str | None = None) -> Snapshot:
    identity = TypeAdapter(Key).validate_python(digest)
    path = private_root(root) / 'v5-snapshots' / f'{identity}.json'
    snapshot = Snapshot.model_validate(read_record(path))
    if snapshot.digest != digest:
        raise ValueError('Snapshot commitment differs')
    if (snapshot.selection.purpose == 'untouched'
            and not _snapshot_release(root, digest)):
        owner_path = path.parent.parent / 'v5-snapshot-owners' / path.name
        if not owner_reference or read_record(owner_path)['owner_reference'] != owner_reference:
            raise ValueError('Untouched snapshot requires owner authorization')
    return snapshot


def discover_snapshots(root: Path, *, owner_reference: str | None = None) -> tuple[Snapshot, ...]:
    visible = []
    for path in sorted((private_root(root) / 'v5-snapshots').glob('*.json')):
        try:
            visible.append(inspect_snapshot(root, path.stem, owner_reference=owner_reference))
        except ValueError as error:
            if str(error) != 'Untouched snapshot requires owner authorization':
                raise
    return tuple(visible)


def verify_snapshot(root: Path, digest: str, *, owner_reference: str | None = None) -> Snapshot:
    snapshot = inspect_snapshot(root, digest, owner_reference=owner_reference)
    if _resolve(root, snapshot.selection, owner_reference=owner_reference) != snapshot:
        raise ValueError('Snapshot selection or qualification differs from replay')
    return snapshot


def release_snapshot(root: Path, digest: str, *, owner_reference: str) -> None:
    if not owner_reference.strip():
        raise ValueError('Release requires independent owner authorization')
    root = private_root(root)
    owner_path = root / 'v5-snapshot-owners' / f'{TypeAdapter(Key).validate_python(digest)}.json'
    if not owner_path.exists() or owner_reference != read_record(owner_path)['owner_reference']:
        raise ValueError('Release requires the retained snapshot owner authorization')
    snapshot = verify_snapshot(root, digest, owner_reference=owner_reference)
    if snapshot.selection.purpose != 'untouched':
        raise ValueError('Only untouched populations require an exposure record')
    root = private_root(root)
    path = root / 'v5-releases' / f'{digest}.json'
    with locked(root / '.v5-untouched-execution.lock'), locked(root / '.v5-snapshot.lock'):
        put_record(path, {'snapshot': digest, 'cases': [identity for identity, _ in snapshot.roster],
                          'owner_reference': owner_reference, 'scope': 'development'})


def load_cases(root: Path, snapshot: Snapshot) -> tuple[Admission, ...]:
    admissions = {row.case_id: row for row in _all_admissions(root)}
    return tuple(_checked_entry(admissions, identity, commitment) for identity, commitment in snapshot.roster)


def _resolve(root, selection, *, owner_reference=None):
    root = private_root(root)
    admitted = {row.case_id: row for row in _all_admissions(root)}
    if selection.portfolio_revision:
        path = root / 'v5-portfolios' / f'{selection.portfolio_revision}.json'
        portfolio = Portfolio.model_validate(read_record(path))
        if portfolio.digest != selection.portfolio_revision:
            raise ValueError('Pinned portfolio commitment differs')
        rows = [_checked_entry(admitted, identity, digest) for identity, digest in portfolio.admissions]
    else:
        if set(selection.case_ids) - admitted.keys():
            raise ValueError('Snapshot requires admitted case IDs')
        rows = [admitted[identity] for identity in selection.case_ids]
    visibility = 'untouched' if selection.purpose == 'untouched' else 'development'
    if any(row.visibility != visibility and
           (visibility != 'development' or not _case_released(root, row.case_id)) for row in rows):
        raise ValueError('Snapshot selector crosses the development and untouched custody boundary')
    selected = [row for row in rows if all(result.met for result in
                criteria_results(selection.eligibility, row.reference))]
    if not selected:
        raise ValueError('Snapshot selection must contain at least one eligible case')
    for row in selected:
        if verify_case(root, row.case_id, owner_reference=owner_reference).admission != row:
            raise ValueError('Admission differs from retained case qualification')
    weight = AnnotationWeight(numerator=sum(len(row.reference.proofs) for row in selected),
                              denominator=sum(len(row.reference.graph_edges) for row in selected))
    return Snapshot(selection=selection, roster=tuple(_entry(row) for row in selected), weight=weight)


def _owned_untouched(root: Path, owner_reference: str):
    for item in _all_admissions(root):
        if item.visibility != 'untouched' or _case_released(root, item.case_id):
            continue
        try:
            case_result(root, item.case_id, owner_reference=owner_reference)
        except ValueError as error:
            if str(error) != 'Untouched case requires its retained owner authorization':
                raise
        else:
            yield item


def _checked_entry(admissions, identity, commitment):
    row = admissions.get(identity)
    if row is None or _entry(row)[1] != commitment:
        raise ValueError('Snapshot admission commitment differs')
    return row


def _entry(row):
    return row.case_id, value_digest(row.model_dump(mode='json'))


def _store(path, value):
    with locked(path.parent.parent / '.v5-snapshot.lock'):
        put_record(path, value.model_dump(mode='json'))

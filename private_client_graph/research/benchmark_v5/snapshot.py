"""Explicit immutable publication from independently admitted documentary histories."""
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from private_client_graph.research.retained_inputs import value_digest

from .case import admitted_cases, verify_case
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
    visibility = 'untouched' if owner_reference else 'development'
    with locked(root / '.v5-admission.lock'):
        rows = [item for item in admitted_cases(root) if item.visibility == visibility]
        portfolio = Portfolio(visibility=visibility, admissions=tuple(_entry(item) for item in rows))
    _store(root / 'v5-portfolios' / f'{portfolio.digest}.json', portfolio)
    return portfolio


def publish_snapshot(root: Path, selection: SnapshotSelection, *, owner_reference: str | None = None) -> Snapshot:
    root = private_root(root)
    if selection.purpose == 'untouched' and not owner_reference:
        raise ValueError('Untouched publication requires owner authorization')
    snapshot = _resolve(root, selection, verify_case)
    _store(root / 'v5-snapshots' / f'{snapshot.digest}.json', snapshot)
    return snapshot


def inspect_snapshot(root: Path, digest: str, *, owner_reference: str | None = None) -> Snapshot:
    identity = TypeAdapter(Key).validate_python(digest)
    path = private_root(root) / 'v5-snapshots' / f'{identity}.json'
    snapshot = Snapshot.model_validate(read_record(path))
    if snapshot.digest != digest:
        raise ValueError('Snapshot commitment differs')
    if snapshot.selection.purpose == 'untouched' and not owner_reference:
        raise ValueError('Untouched snapshot requires owner authorization')
    return snapshot


def verify_snapshot(root: Path, digest: str, *, owner_reference: str | None = None) -> Snapshot:
    snapshot = inspect_snapshot(root, digest, owner_reference=owner_reference)
    if _resolve(root, snapshot.selection, verify_case) != snapshot:
        raise ValueError('Snapshot selection or qualification differs from replay')
    return snapshot


def load_cases(root: Path, snapshot: Snapshot) -> tuple[Admission, ...]:
    admissions = {row.case_id: row for row in admitted_cases(root)}
    return tuple(_checked_entry(admissions, identity, commitment) for identity, commitment in snapshot.roster)


def _resolve(root, selection, verify):
    admitted = {row.case_id: row for row in admitted_cases(root)}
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
    if any(row.visibility != visibility for row in rows):
        raise ValueError('Snapshot selector crosses the development and untouched custody boundary')
    selected = [row for row in rows if all(result.met for result in
                criteria_results(selection.eligibility, row.reference))]
    if not selected:
        raise ValueError('Snapshot selection must contain at least one eligible case')
    for row in selected:
        if verify(root, row.case_id).admission != row:
            raise ValueError('Admission differs from retained case qualification')
    weight = AnnotationWeight(numerator=sum(len(row.reference.proofs) for row in selected),
                              denominator=sum(len(row.reference.graph_edges) for row in selected))
    return Snapshot(selection=selection, roster=tuple(_entry(row) for row in selected), weight=weight)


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

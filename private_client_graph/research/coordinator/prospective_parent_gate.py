"""Apply the retained Reflector study's parent prerequisites to the immutable roster."""
from bisect import bisect_left
from pathlib import Path

from pydantic import Field, model_validator

from private_client_graph.research.benchmark_v5.contracts import Admission, Contract
from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.research.retained_inputs import value_digest

from .prospective_continuation import COHORTS

_TRUST_ROLES = {'settlor_of', 'trustee_of', 'beneficiary_of'}


class ProspectiveMatching(Contract):
    """Numerical band boundaries approved with the continuation, before any predictions."""

    sources: tuple[int, ...] = Field(min_length=1)
    formal_targets: tuple[int, ...] = Field(min_length=1)
    parent_edges: tuple[int, ...] = Field(min_length=1)
    maximum_control_opportunities: int = Field(ge=0, le=1)

    @model_validator(mode='after')
    def ordered_cutoffs(self):
        for cutoffs in (self.sources, self.formal_targets, self.parent_edges):
            if cutoffs[0] < 1 or tuple(sorted(set(cutoffs))) != cutoffs:
                raise ValueError('Matching band cutoffs must increase from a positive count')
        return self


def parent_gate(root: Path, snapshot: str, parent: dict, cohorts: dict[str, list[str]],
                objectives: dict[str, str], matching: ProspectiveMatching) -> dict:
    bound = verify_snapshot(root, snapshot)
    cases = {case.case_id: case for case in load_cases(root, bound)}
    selected = {name: identities[0] for name, identities in cohorts.items() if len(identities) == 1}
    observations = {row['case_id']: row for row in parent['cases']}
    if (parent['snapshot'] != snapshot or set(selected) != set(COHORTS) or len(cases) != 4
            or set(cases) != set(selected.values()) or set(objectives) != set(cases)
            or not set(observations) <= set(cases)):
        raise JournalIntegrityError('Parent gate needs the original four distinct enrollments and their sealed snapshot')
    reasons = []
    if parent['graph_state'] != 'complete' or parent['state'] == 'cancelled':
        reasons.append('The sealed parent did not complete.')
    rows = {}
    for name in COHORTS:
        case = cases[selected[name]]
        if not isinstance(case, Admission) or not case.reference.proofs:
            raise JournalIntegrityError('A prospective enrollment lacks its independently admitted formal Evidence')
        observation = observations.get(case.case_id)
        row = rows[name] = _measure(case, observation, objectives[case.case_id], matching)
        if row['opportunity_state'] in ('unknown', 'unavailable'):
            reasons.append(f'{name} has {row["opportunity_state"]} parent pruning opportunity.')
        elif name in COHORTS[:2]:
            if row['pruning_opportunities'] < 1:
                reasons.append(f'{name} has measured zero unsupported parent relationships.')
            if row['supported_relationships'] < 2 or not row['preservable_trust_evidence']:
                reasons.append(f'{name} lacks the required parent support and trust Evidence to preserve.')
        elif row['pruning_opportunities'] > matching.maximum_control_opportunities:
            reasons.append(f'{name} exceeds the frozen low-opportunity control allowance.')
    for mechanism, control in zip(COHORTS[:2], COHORTS[2:], strict=True):
        left, right = rows[mechanism], rows[control]
        if left['matching'] != right['matching']:
            reasons.append(f'{mechanism} and {control} do not match on the frozen documentary and parent bands.')
    return {'snapshot': snapshot, 'parent': parent['run_id'], 'parent_digest': value_digest(parent),
            'allowed': not reasons, 'reasons': reasons, 'histories': rows}


def _measure(case: Admission, observation: dict | None, objective: str, matching: ProspectiveMatching) -> dict:
    reference = case.reference
    metrics = {'source_count': len(reference.sources), 'formal_target_count': len(reference.proofs),
               'relationship_types': sorted({edge[1] for edge in reference.graph_edges}), 'parent_edge_count': None,
               'construction_objective': objective}
    row = {'case_id': case.case_id, 'pruning_opportunities': None, 'supported_relationships': None,
           'preservable_trust_evidence': None}
    if observation is None or observation['outcome'] == 'unattempted':
        return {**row, **metrics, 'opportunity_state': 'unknown', 'matching': None}
    if observation['outcome'] != 'scored':
        return {**row, **metrics, 'opportunity_state': 'unavailable', 'matching': None}
    missed = {tuple(edge) for edge in observation['fn']}
    observed_evidence = {tuple(proof['edge']) for proof in observation.get('proofs', ())
                         if (proof['coverage_bounds'].get('lower') or 0) > 0}
    opportunities = sum(edge[1] == 'parent_of' for edge in observation['fp'])
    count = observation['tp'] + len(observation['fp'])
    supported = [proof for proof in reference.proofs if (proof.edge[1] in _TRUST_ROLES
                 and tuple(proof.edge) in observed_evidence and tuple(proof.edge) not in missed and (proof.multi_source == 'qualified' or
                 any(len({member.source_id for member in option.members}) > 1 for option in proof.alternatives)))]
    return {**row, **metrics, 'pruning_opportunities': opportunities, 'parent_edge_count': count,
            'opportunity_state': 'positive' if opportunities else 'zero', 'supported_relationships': observation['tp'],
            'preservable_trust_evidence': [list(proof.edge) for proof in supported],
            'matching': {'sources': bisect_left(matching.sources, len(reference.sources)),
                         'formal_targets': bisect_left(matching.formal_targets, len(reference.proofs)),
                         'parent_edges': bisect_left(matching.parent_edges, count),
                         'relationship_types': metrics['relationship_types'], 'construction_objective': objective}}

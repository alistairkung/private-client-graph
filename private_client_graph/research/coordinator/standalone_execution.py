"""Bind independently reviewed standalone plans and native scientific measurements."""

import json
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import Field, model_validator

from private_client_graph.extraction.final_supported_relationships import relationship_key
from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.benchmark_v5.contracts import CaseResult, Contract, Key, Text
from private_client_graph.research.benchmark_v5.retained_case import RetainedAdmission
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest

from .standalone_completion import StandaloneCompletion
from .prospective_continuation import (
    CONTINUATION_PROFILE, ROSTER_CONTINUATION_PROFILE, ProspectiveContinuation, ProspectiveRosterContinuation,
)
from .prospective_parent_gate import ProspectiveMatching

if TYPE_CHECKING:
    from .contracts import RoundPlan


_PROFILE: Final = 'pcg-standalone-decoy-execution-v1'
_PROTOCOL: Final = 'pcg-development-scientific-admission-v1'
_RETAINED: Final = 'd5b914a6e25ca3ed29f6183667fbae01c0003775a9a3b7696f0113294e25a53b'
_PROTOCOLS = Path(__file__).resolve().parents[3] / 'research/protocols'
_PLAN_PATH = _PROTOCOLS / 'benchmark-v5-standalone-decoy-precommitment.json'
_REVIEW_PATH = _PROTOCOLS / 'benchmark-v5-standalone-decoy-execution-review.md'


class PriorStandaloneCase(Contract):
    admission: RetainedAdmission
    original_grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    original_terminal: str = Field(pattern=r'^[a-f0-9]{64}$')
    original_slot: Key

    def verify(self) -> tuple[CaseResult, str]:
        from .authority import open_grant
        from .study import study_directory, verify_study

        source = self.admission.source_root
        if not source.is_absolute() or source.resolve() != source or not (source / 'live-task.json').is_file():
            raise JournalIntegrityError('Continuation requires the original standalone custody root')
        grant, _ = open_grant(source)
        profile = grant.spec.standalone_execution
        if (grant.digest != self.original_grant or profile is None
                or profile.prospective is not None or profile.retained_case is not None):
            raise JournalIntegrityError('The continuation does not identify the original standalone grant')
        replay = verify_study(source)
        round_id = retained_round().round_id
        terminal = replay['status']['terminal']
        if (terminal is None or terminal['reason'] == 'integrity_stop'
                or value_digest(terminal) != self.original_terminal
                or replay['rounds'].get(round_id, {}).get('verdict') != 'inconclusive'
                or (study_directory(source) / 'rounds' / round_id / 'snapshot.json').exists()):
            raise JournalIntegrityError('The retained standalone round must be closed, settled and unevaluated')
        directory = study_directory(source) / 'rounds' / round_id
        selected = read_record(directory / 'cases' / f'{self.original_slot}.json')
        if selected['case_id'] != self.admission.case_id or (directory / 'eligibility' / f'{self.original_slot}.json').exists():
            raise JournalIntegrityError('The retained Case must come from the original unassessed commission')
        cohort = selected['request']['cohort']
        if cohort not in {group.name for group in retained_round().cohorts}:
            raise JournalIntegrityError('The retained commission does not belong to the frozen cohorts')
        return self.admission.result(replay=True), cohort


class ProspectiveAdmission(Contract):
    checkpoint_root: Path
    checkpoint_grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    review: Path


class ScientificReview(Contract):
    checkpoint_grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    precommitment: str = Field(pattern=r'^[a-f0-9]{64}$')
    decision: Literal['approved']
    reviewer: Text
    rationale: Text


class StandaloneExecution(Contract):
    profile: Literal['pcg-standalone-decoy-execution-v1', 'pcg-standalone-prospective-execution-v1',
                     'pcg-standalone-prospective-continuation-v1', 'pcg-standalone-prospective-continuation-v2'] = _PROFILE
    admission_policy: Literal['pcg-development-scientific-admission-v1'] = _PROTOCOL
    precommitment: str = Field(default=_RETAINED, pattern=r'^[a-f0-9]{64}$')
    independent_review: str = Field(pattern=r'^[a-f0-9]{64}$')
    maximum_commissions: int = Field(ge=1, le=12)
    prospective: ProspectiveAdmission | None = Field(default=None, exclude_if=lambda value: value is None)
    state_aware_cases: bool = Field(default=False, exclude_if=lambda value: not value)
    decision_context: Literal['pcg-standalone-decision-context-v1', 'pcg-standalone-decision-context-v2'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    retained_case: PriorStandaloneCase | None = Field(default=None, exclude_if=lambda value: value is None)
    completion: StandaloneCompletion | None = Field(default=None, exclude_if=lambda value: value is None)
    continuation: ProspectiveContinuation | ProspectiveRosterContinuation | None = Field(
        default=None, exclude_if=lambda value: value is None)
    matching: ProspectiveMatching | None = Field(default=None, exclude_if=lambda value: value is None)
    reasoning_attempts: int = Field(ge=7, le=120)

    @property
    def schedules_evaluation(self) -> bool:
        return self.completion is not None or self.prospective is not None

    @model_validator(mode='after')
    def continuation_limits(self):
        if self.decision_context == 'pcg-standalone-decision-context-v2' and self.profile != ROSTER_CONTINUATION_PROFILE:
            raise ValueError('Compact execution context requires the prospective roster continuation')
        if self.profile in {CONTINUATION_PROFILE, ROSTER_CONTINUATION_PROFILE}:
            minimum = 2 if self.profile == ROSTER_CONTINUATION_PROFILE else 3
            if (self.continuation is None or self.continuation.version != self.profile
                    or self.matching is None or self.prospective is None or self.retained_case or self.completion
                    or not self.state_aware_cases or not self.decision_context
                    or self.maximum_commissions < minimum or self.reasoning_attempts < 16):
                raise ValueError('Prospective continuation requires a reviewed plan, retained enrollment and remaining Case authority')
            return self
        if self.continuation is not None or self.matching is not None or self.maximum_commissions > 7 or self.reasoning_attempts > 50:
            raise ValueError('Expanded continuation allowances require the versioned retained-study profile')
        if self.profile != _PROFILE:
            if (self.prospective is None or self.retained_case or self.completion or not self.state_aware_cases
                    or not self.decision_context or self.maximum_commissions < 4 or self.reasoning_attempts < 16):
                raise ValueError('Prospective execution requires fresh Cases, an independently reviewed checkpoint and state-aware decisions')
            return self
        if self.prospective is not None or self.precommitment != _RETAINED or self.maximum_commissions > 5:
            raise ValueError('The historical profile requires its original commitment and at most five commissions')
        if self.completion:
            if (self.retained_case is not None or not self.state_aware_cases or not self.decision_context
                    or self.maximum_commissions > 3):
                raise ValueError('Roster completion requires the state-aware decision interface and at most three commissions')
        elif self.maximum_commissions < 3 or self.reasoning_attempts < 16:
            raise ValueError('Standalone discovery and enrollment require the original minimum allowances')
        return self


def reviewed_round(profile: StandaloneExecution) -> 'RoundPlan':
    if profile.prospective is None:
        if profile.independent_review != checksum(_REVIEW_PATH.read_bytes()):
            raise ValueError('Standalone execution requires the reviewed measurement and Evidence interpretation')
        return retained_round()

    from .authority import open_grant
    from .contracts import RoundPlan
    from .study import verify_study

    admission = profile.prospective
    source, review_path = admission.checkpoint_root, admission.review
    if any(not path.is_absolute() or path.resolve() != path for path in (source, review_path)):
        raise ValueError('Prospective admission requires canonical checkpoint and review paths')
    review_bytes = review_path.read_bytes()
    if checksum(review_bytes) != profile.independent_review:
        raise JournalIntegrityError('The independent scientific review differs from the approved artifact')
    review = ScientificReview.model_validate_json(review_bytes)
    if (review.checkpoint_grant, review.precommitment) != (admission.checkpoint_grant, profile.precommitment):
        raise JournalIntegrityError('The scientific review approves a different checkpoint or commitment')
    checkpoint, _ = open_grant(source)
    if checkpoint.digest != admission.checkpoint_grant or checkpoint.spec.precommitment is None:
        raise JournalIntegrityError('Prospective execution requires the original reasoning-only checkpoint grant')
    runtime = profile.continuation.checkpoint_runtime if profile.continuation else None
    if runtime and runtime.revision != checkpoint.revision:
        raise JournalIntegrityError('The checkpoint and retained execution must bind the original reviewed revision')
    replay = runtime.verify('private_client_graph.research.coordinator', source) if runtime else verify_study(source)
    commitment = replay['precommitment']
    if commitment is None or commitment['digest'] != profile.precommitment:
        raise JournalIntegrityError('Prospective execution differs from the replayed scientific commitment')
    if checkpoint.spec.overnight:
        from .overnight import approved_review

        if review.model_dump(mode='json') != approved_review(source, checkpoint, commitment):
            raise JournalIntegrityError('Overnight execution differs from its independently replayed approval')
    return RoundPlan.model_validate(commitment['plan'])


def retained_round() -> 'RoundPlan':
    from .contracts import RoundPlan

    record = read_record(_PLAN_PATH)
    plan = RoundPlan.model_validate(record['plan'])
    if record['digest'] != _RETAINED or value_digest(plan.model_dump(mode='json')) != _RETAINED:
        raise JournalIntegrityError('The retained standalone precommitment changed')
    return plan


def research_result(root: Path, result: dict, plan: 'RoundPlan', profile: StandaloneExecution) -> dict:
    if profile.prospective is not None:
        # A prospective stopping rule may differ from the decoy study's rule table.
        parent_cases = {row['case_id']: row for row in result['comparison']['left']['cases']}
        return {
            'profile': profile.profile,
            'status': 'requires_scientific_interpretation',
            'histories': _measure(root, result, parent_cases),
        }
    return _historical_research_result(root, result, plan)


def _historical_research_result(root: Path, result: dict, plan: 'RoundPlan') -> dict:
    """Project the audited native result without changing the architecture verdict."""
    comparison = result['comparison']
    left, right = comparison['left'], comparison['right']
    if (comparison['classification'] != 'controlled_intervention'
            or comparison.get('evidence_pairing') != 'exact-parent-v1'
            or left['snapshot'] != result['snapshot'] or right['snapshot'] != result['snapshot']
            or right['operations']['upstream_run_id'] != left['run_id']):
        return _decision(plan, {'lineage': 'invalid_or_unverified'})
    groups = {group.name: result['cohorts'].get(group.name, []) for group in plan.cohorts}
    members = [identity for group in groups.values() for identity in group]
    snapshots = ({row['case_id'] for row in arm['cases']} for arm in (left, right))
    if (any(len(group) != 1 for group in groups.values()) or len(set(members)) != 4
            or any(set(members) != roster for roster in snapshots)):
        return _decision(plan, {'lineage': 'valid', 'enrollment': 'incomplete'})

    parent_cases = {row['case_id']: row for row in left['cases']}
    rows = _measure(root, result, parent_cases)
    measured = {row['case_id']: row for row in rows}
    paired = all(row['false_positive_removals'] is not None for row in rows)
    evidence = comparison['evidence_classification'] == 'controlled_intervention'
    evidence_bounds = (comparison['evidence']['paired_bounds']['evidence_adjusted_f1'] if evidence else {})
    preservation = _preservation(rows, evidence_bounds, paired)
    graph_delta = _graph_delta(comparison)
    mechanism = [measured[groups[group.name][0]] for group in plan.cohorts if not group.control]
    controls = [measured[groups[group.name][0]] for group in plan.cohorts if group.control]
    states, imbalance, effect = _cohort_states(mechanism, controls, comparable=evidence)
    states.update(lineage='valid', enrollment='complete', preservation=preservation,
                  paired_delivery='complete' if paired else 'incomplete',
                  formal_evidence='comparable' if evidence else 'withheld_or_insufficient',
                  graph_signal=_signal(graph_delta, Fraction(str(plan.outcome.support_at_least)),
                                       Fraction(str(plan.outcome.disconfirm_at_most))))
    return _decision(plan, states) | {
        'graph_f1_delta_exact': _format(graph_delta), 'opportunity_imbalance': _format(imbalance),
        'mechanism_minus_control': _format(effect), 'evidence_preservation_bounds': evidence_bounds,
        'histories': rows,
    }


def _measure(root: Path, result: dict, parent_cases: dict) -> list[dict]:
    # compare_runs has already reconstructed and verified every native child observation.
    child_audits = {row['case_id']: row['reflection'] for row in Bundle.open(root / result['treatment']).results()}
    rows = []
    for diagnostic in result['cases']:
        identity = diagnostic['case_id']
        parent = diagnostic['baseline_delivery']
        child = diagnostic['treatment_delivery']
        opportunities = parent_cases[identity]['fp'] if parent == 'scored' else None
        incorrect = diagnostic.get('true_positive_removals')
        correct = diagnostic.get('false_positive_removals')
        rate = None
        if parent == child == 'scored':
            audit = child_audits.get(identity)
            if not audit or audit['status'] != 'completed' or audit['parent_run_id'] != result['baseline']:
                raise JournalIntegrityError('Scored treatment lacks an exact child replay')
            if correct is None or incorrect is None or opportunities is None:
                raise JournalIntegrityError('Scored treatment lacks authoritative removal diagnostics')
            _verify_removals(audit, correct, incorrect, opportunities)
            rate = Fraction(len(correct), len(opportunities)) if opportunities else None
        degraded, unresolved = _proof_diagnostics(diagnostic, incorrect) if incorrect is not None else (None, None)
        rows.append({'case_id': identity, 'parent_delivery': parent, 'child_delivery': child,
                     'parent_false_positive_edges': opportunities, 'false_positive_removals': correct,
                     'supported_edge_removals': incorrect, 'rate': _format(rate),
                     'surviving_evidence_degradation': degraded, 'surviving_evidence_uncertainty': unresolved,
                     'new_unavailable': parent == 'scored' and child not in ('scored', 'unattempted')})
    return rows


def _verify_removals(audit: dict, correct: list, incorrect: list, opportunities: list) -> None:
    removed = set()
    for decision in audit['decisions']:
        if decision['status'] == 'remove':
            edge = decision['relationship']
            removed.add(relationship_key(edge['source_name'], edge['relationship_type'], edge['target_name']))
    if removed != {tuple(edge) for edge in correct + incorrect} or not (
            {tuple(edge) for edge in correct} <= {tuple(edge) for edge in opportunities}):
        raise JournalIntegrityError('Canonical removal diagnostics differ from the exact child decisions')


def _proof_diagnostics(diagnostic: dict, removed: list) -> tuple[list, list]:
    parent = {row['target_id']: row for row in diagnostic['baseline_proofs']}
    child = {row['target_id']: row for row in diagnostic['treatment_proofs']}
    removed_edges = {tuple(edge) for edge in removed}
    degraded, unresolved = [], []
    for target in sorted(parent.keys() | child.keys()):
        if target not in parent or target not in child:
            unresolved.append(target)
            continue
        if tuple(parent[target]['edge']) in removed_edges:
            continue
        before, after = parent[target]['coverage_bounds'], child[target]['coverage_bounds']
        if before['lower'] is not None and after['upper'] is not None and after['upper'] < before['lower']:
            degraded.append(target)
        elif not before['determinate'] or not after['determinate']:
            unresolved.append(target)
    return degraded, unresolved


def _preservation(rows: list[dict], bounds: dict, paired: bool) -> str:
    upper = bounds.get('upper')
    if any(row['supported_edge_removals'] or row['new_unavailable'] for row in rows) or (upper is not None and upper < 0):
        return 'breach'
    lower = bounds.get('lower')
    return 'met' if paired and lower is not None and lower >= 0 else 'unknown'


def _cohort_states(mechanism: list[dict], controls: list[dict], *, comparable: bool) -> tuple[dict, Fraction | None, Fraction | None]:
    mechanism_opportunity, control_opportunity = (_opportunity(rows, comparable) for rows in (mechanism, controls))
    imbalance = effect = None
    if mechanism_opportunity == control_opportunity == 'both_positive':
        a, b, c, d = (len(row['parent_false_positive_edges']) for row in (*mechanism, *controls))
        imbalance = max(Fraction(a + b, c + d), Fraction(c + d, a + b),
                        Fraction(a, b), Fraction(b, a), Fraction(c, d), Fraction(d, c))
        rates = [row['rate'] for row in (*mechanism, *controls)]
        if all(rate is not None for rate in rates):
            ra, rb, rc, rd = map(Fraction, rates)
            effect = (ra + rb - rc - rd) / 2
    imbalance_state = 'undefined' if imbalance is None else 'below' if imbalance < 2 else 'at' if imbalance == 2 else 'above'
    states = {'mechanism_opportunity': mechanism_opportunity, 'control_opportunity': control_opportunity,
              # These cutoffs are taken from the immutable GPT-5.5 stopping_rule.
              'imbalance': imbalance_state,
              'cohort_signal': _signal(effect, Fraction('0.10'), Fraction(0))}
    return states, imbalance, effect


def _opportunity(rows: list[dict], comparable: bool) -> str:
    if not comparable or any(row['parent_false_positive_edges'] is None for row in rows):
        return 'unmeasured'
    return ('both_positive', 'one_zero', 'both_zero')[sum(not row['parent_false_positive_edges'] for row in rows)]


def _graph_delta(comparison: dict) -> Fraction | None:
    if 'graph_f1' not in comparison['deltas']:
        return None
    scores = []
    for arm in ('left', 'right'):
        report = comparison[arm]
        # The native Graph F1 ratio expressed exactly for comparison at decimal cutoffs.
        tp2 = 2 * report['true_positive']
        denominator = tp2 + report['false_positive'] + report['false_negative']
        score = Fraction(tp2, denominator) if denominator else Fraction(0)
        if float(score) != report['graph_f1']:
            raise JournalIntegrityError('Canonical Graph F1 differs from its reported counts')
        scores.append(score)
    return scores[1] - scores[0]


def _signal(value: Fraction | None, support: Fraction, disconfirm: Fraction) -> str:
    if value is None:
        return 'undefined'
    if value >= support:
        return 'support_range'
    if value <= disconfirm:
        return 'disconfirm_range'
    return 'between'


def _decision(plan: 'RoundPlan', states: dict) -> dict:
    """Apply only the frozen author's ordered exact-state matches."""
    for row in json.loads(plan.stopping_rule)['rules']:
        if all(states.get(axis) in (allowed if isinstance(allowed, list) else [allowed])
               for axis, allowed in row['when'].items()):
            return {'profile': _PROFILE, 'rule': row['id'], 'verdict': row['verdict'], 'states': states}
    raise JournalIntegrityError('The precommitted rule table lacks a terminal disposition')


def _format(value: Fraction | None) -> str | None:
    return str(value) if value is not None else None

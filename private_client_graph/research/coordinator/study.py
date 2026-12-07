"""Translate a committed study into native Case and Evaluation operations."""

from collections.abc import Callable
from concurrent.futures import Executor, Future
from datetime import datetime, timezone
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any

from private_client_graph.research.agent_designs import get_agent_design
from private_client_graph.research.benchmark_v5.case import (
    CasePlan, _documentary_identity, cancel_case, case_result, case_status, continue_case, dispatch_case, preflight_case,
    submit_case,
)
from private_client_graph.research.benchmark_v5.comparison import (
    ComparisonPlan, ConfigurationChange, freeze_comparison, operational_changes,
)
from private_client_graph.research.benchmark_v5.contracts import CaseResult, Hypothesis as CaseHypothesis, Limits
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationPlan, EvaluationRequest, EvaluationResult, cancel_evaluation, continue_evaluation, discover_designs, evaluation_status,
    preflight_evaluation, submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.protected_rsi import (
    ProtectedPair, protected_pair, read_protected_pair, read_rsi_publication, runtime_digest,
)
from private_client_graph.research.benchmark_v5.providers import CaseProvider, OpenRouter, Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.retained_case import case_with_custody
from private_client_graph.research.benchmark_v5.snapshot import (
    SnapshotSelection, inspect_snapshot, load_cases, publish_snapshot, verify_snapshot,
)
from private_client_graph.research.benchmark_v5.storage import CaseCapacity, JournalIntegrityError, LiveAuthority, locked, put_record, read_record
from private_client_graph.research.evidence_stage import (
    AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, AGENT_PEAK_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT,
    JUDGE_PRICING, _maximum,
)
from private_client_graph.research.execution import Provider
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import Judge

from .authority import (
    CHECKPOINT_JUDGMENTS_PER_ARM,
    RSI_IMPLEMENTATION, Budget, CapacityError, Design, ProviderLimits, StudyPlan, available, dispatch_deadline, study_implementation_budget,
    native_operation_identity, open_grant, provider_available, reserve_capacity, rsi_protection, settle_capacity, settle_case_capacity,
    study_ledger, verify_capacity,
)
from .contracts import CloseRound, Commission, Eligibility, RoundPlan, RoundRef, RunRef, Slot
from .outcomes import round_result, round_summary
from .rsi_confirmed import CandidateDiffReview, confirmed_round, require_candidate_review
from .rsi_contracts import ImplementationAdmission, PromoteCandidate, RsiAdmissionRequest, RsiImplementationDispatch
from .standalone_completion import ControlRecovery, EnrolledCase
from .standalone_execution import research_result, reviewed_round
from .prospective_continuation import COHORTS, ProspectiveRosterContinuation
from .prospective_parent_gate import ProspectiveMatching, parent_gate
from .tool_feedback import ToolValidationError
from .rsi_implementation import (
    RfiHandler,
    ImplementationTransport, dispatch_implementation, implementation_active, reconcile_implementation, verify_implementation,
)
from .rsi_feasibility import require_feasible_thresholds
from .rsi_live_graphs import LiveGraphTransport, reconcile_live_graphs
from .rsi_live_fixed import (
    BaselineEvaluationError, architecture_budget, architecture_directory, evaluate_architecture,
    settle_architecture, treatment_window, verified_comparator,
)
from .rsi_operations import active_rsi_jobs, admit_recorded_rsi, cancel_rsi_jobs, verify_rsi_jobs
from .rsi_rounds import (
    GraphTransport, admitted_runtime, baseline_runtime, evaluate_arm, incumbent, job_key, prepare_implementation,
    promotion_disposition, promotion_event, research_runtime, round_lineage, verify_intervention_grant,
    verified_architecture_reference,
)


_GRAPH_DOLLARS = _maximum(AGENT_PEAK_PRICING, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT)
_JUDGE_DOLLARS = _maximum(JUDGE_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT)


def study_directory(root: Path) -> Path:
    return study_ledger(root) / 'coordinator'


def _records(directory: Path) -> list[dict]:
    return [read_record(path) for path in sorted(directory.glob('*.json'))]


class _CaseBoundary(OpenRouter):
    def __init__(self, provider: CaseProvider, check_dispatch: Callable[[], None]):
        self.provider = provider
        self.check_dispatch = check_dispatch

    def __call__(self, packet: Packet) -> ProviderResponse:
        self.check_dispatch()
        return self.provider(packet)


class Study:
    def __init__(self, root: Path, *, executor: Executor, case_provider: CaseProvider, candidate: Provider,
                 judge: Judge | None = None, api_key: str = '',
                 rsi_transport: ImplementationTransport | None = None,
                 rsi_graphs: GraphTransport | LiveGraphTransport | None = None):
        self.root = root.resolve()
        self.directory = study_directory(self.root)
        self.plan, _ = open_grant(self.root)
        self.deadline = dispatch_deadline(self.root, self.plan)
        self.executor = executor
        self.case_provider = _CaseBoundary(case_provider, self.check_dispatch)
        self.candidate = candidate
        self.judge = judge
        self.api_key = api_key
        self.rsi_transport = rsi_transport
        self.rsi_graphs = rsi_graphs
        self.pending: dict[str, Future[CaseResult]] = {}

    @property
    def owner_cancelled(self) -> bool:
        delegation = self.plan.spec.overnight
        return ((self.directory / 'cancel.json').exists()
                or delegation is not None and (delegation.root / 'cancel.json').exists())

    def check_dispatch(self) -> None:
        if (self.directory.parent / 'v5-tool-integrity-stop.json').exists():
            raise JournalIntegrityError('Native Case Generation recorded a shared integrity stop')
        if self.owner_cancelled:
            raise CapacityError('The owner cancelled the study')
        if datetime.now(timezone.utc) >= self.deadline:
            raise CapacityError('The study deadline has passed')

    def should_stop_dispatch(self) -> bool:
        try:
            self.check_dispatch()
        except (CapacityError, JournalIntegrityError):
            return True
        return False

    def admit_rsi(self, action: RsiAdmissionRequest) -> dict:
        if any(child['kind'] != 'recorded_rsi' for child in _active_children(self.directory)):
            raise ValueError('Reconcile active native work before an RSI admission')
        result = admit_recorded_rsi(self.root, self.directory, self.plan, action,
                                    protected=self.plan.interpretation + self.protected_capacity(),
                                    check_dispatch=self.check_dispatch)
        return result.model_dump(mode='json')

    def implement_rsi(self, action: RsiImplementationDispatch, *, recovery: bool = False,
                      extra_protection: Budget = Budget(), research_feedback: RfiHandler | None = None) -> dict:
        if self.rsi_transport is None:
            raise ValueError('The trusted RSI implementation transport is unavailable')
        policy = self.plan.spec.rsi_study
        key = RSI_IMPLEMENTATION
        if policy is not None:
            if action.round_id is None:
                raise ValueError('Select the precommitted intervention round')
            directory, plan = self._round(RoundRef(round_id=action.round_id))
            if plan.intervention is None or any((directory / name).exists() for name in ('result.json', 'closed.json')):
                raise ValueError('Implement only an open, precommitted RSI intervention')
            if recovery and (policy.live is None or policy.live.campaign is None):
                raise ValueError('Coding recovery requires a campaign grant')
            key = job_key(plan.round_id, recovery=recovery)
        if any(child['kind'] != 'rsi_implementation' or child['id'] != key
               for child in _active_children(self.directory)):
            raise ValueError('Reconcile active native work before RSI implementation')
        if policy is not None:
            key = prepare_implementation(self.directory, policy, plan, self.rsi_transport, recovery=recovery)
        protected = self.protected_capacity(exclude_implementation=True)
        outcome = dispatch_implementation(self.root, self.directory, self.plan, self.rsi_transport,
            protected=self.plan.interpretation + protected + extra_protection, check_dispatch=self.check_dispatch, key=key,
            protected_providers=self.protected_providers(exclude_implementation=True, reasoning_extra=extra_protection),
            research_feedback=research_feedback)
        return outcome.model_dump(mode='json')

    def verify_architecture_reference(self, reference: str) -> str | None:
        if reference == 'incumbent':
            _verify_committed_promotions(self.root, self.directory, self.plan)
        return verified_architecture_reference(self.root, self.directory, self.plan, reference)

    def execute_confirmed_round(self, review: CandidateDiffReview | None = None) -> None:
        if (self.directory / 'terminal.json').exists():
            return
        policy = self.plan.spec.rsi_study
        assert policy and policy.live and policy.live.confirmed_execution
        plan, record, lineage = confirmed_round(self.plan)
        directory = self._round_dir(plan)
        self._commit_round(plan)
        if read_record(directory / 'plan.json') != record or _retained_lineage(directory) != lineage:
            raise JournalIntegrityError('Execution altered the confirmed proposal or its lineage')
        if (directory / 'result.json').exists() or (directory / 'closed.json').exists():
            return
        if not (self.directory / job_key(plan.round_id) / 'result.json').exists():
            self._require_time_for_run(treatment_window(self.plan))
        implementation = self.implement_rsi(RsiImplementationDispatch(stage='implementation', round_id=plan.round_id))
        admission = implementation['implementation']
        if admission and admission['disposition'] == 'passed':
            if policy.live.confirmed_execution.resume_before_coding:
                require_candidate_review(directory, self.plan, ImplementationAdmission.model_validate(admission), review)
            self.evaluate(RoundRef(round_id=plan.round_id))
        else:
            self.close_round(CloseRound(round_id=plan.round_id,
                                        rationale='The confirmed candidate did not pass independent implementation admission.'))

    def initial_recovery_round(self) -> None:
        policy = self.plan.spec.rsi_study
        live = policy.live if policy else None
        if live is None or live.retry_untested_round is None or (self.directory / 'terminal.json').exists():
            return
        from .rsi_baseline_recovery import retained_recovery_round

        assert live.baseline_recovery is not None
        plan, record, lineage = retained_recovery_round(live.baseline_recovery.source_root, live.retry_untested_round)
        self._commit_round(plan)
        path = self._round_dir(plan)
        if read_record(path / 'plan.json') != record or _retained_lineage(path) != lineage:
            raise JournalIntegrityError('Recovery altered the original scientific commitment or Git lineage')

    def pending_recovery_operation(self) -> str | None:
        policy = self.plan.spec.rsi_study
        retry = policy.live.retry_untested_round if policy and policy.live else None
        if retry is None:
            return None
        directory = self._round_dir(RoundRef(round_id=retry.round_id))
        if (directory / 'result.json').exists() or (directory / 'closed.json').exists():
            return None
        result = self.directory / job_key(retry.round_id) / 'result.json'
        if not result.exists():
            return 'implement_rsi'
        admission = read_record(result)['implementation']
        return 'evaluate' if admission and admission['disposition'] == 'passed' else 'close_round'

    def initial_standalone_round(self) -> None:
        profile = self.plan.spec.standalone_execution
        if profile is None or (self.directory / 'terminal.json').exists():
            return
        self.check_dispatch()
        plan = self.standalone_round
        self._commit_round(plan)
        completion = self.standalone_completion
        continuation = self.prospective_continuation
        carried = completion[0] if completion else continuation[0] if continuation else ()
        if carried:
            directory = self._round_dir(plan)
            for item in carried:
                enrollment, result = item.binding, item.result
                assert result.admission is not None
                put_record(self.root / 'v5-retained-cases' / f'{result.case_id}.json', enrollment.admission.model_dump(mode='json'))
                put_record(self.root / 'v5-admissions' / f'{result.case_id}.json', result.admission.model_dump(mode='json'))
                put_record(directory / 'cases' / f'{enrollment.slot}.json', item.case_record)
                self._retain_completed_case(Slot(round_id=plan.round_id, slot=enrollment.slot), item.case_record, result)
                put_record(directory / 'eligibility' / f'{enrollment.slot}.json', item.eligibility)
        elif profile.retained_case is not None:
            result, cohort = profile.retained_case.verify()
            prior = profile.retained_case
            record = {'case_id': result.case_id, 'request': {'cohort': cohort}, 'retained': True}
            directory = self._round_dir(plan)
            put_record(self.root / 'v5-retained-cases' / f'{result.case_id}.json', prior.admission.model_dump(mode='json'))
            assert result.admission is not None
            put_record(self.root / 'v5-admissions' / f'{result.case_id}.json', result.admission.model_dump(mode='json'))
            put_record(directory / 'cases' / f'{prior.original_slot}.json', record)
            self._retain_completed_case(Slot(round_id=plan.round_id, slot=prior.original_slot), record, result)

    @cached_property
    def standalone_round(self) -> RoundPlan:
        return self.plan.standalone_round()

    @cached_property
    def standalone_completion(self) -> tuple[tuple[EnrolledCase, ...], ControlRecovery] | None:
        profile = self.plan.spec.standalone_execution
        return profile.completion.verify() if profile and profile.completion else None

    @cached_property
    def prospective_continuation(self) -> tuple[tuple[EnrolledCase, ...], ControlRecovery | None] | None:
        profile = self.plan.spec.standalone_execution
        return profile.continuation.carried(profile.precommitment) if profile and profile.continuation else None

    def outstanding_control_commissions(self, directory: Path) -> tuple[str, ...]:
        profile = self.plan.spec.standalone_execution
        if profile is None or profile.continuation is None:
            return ()
        count_carried = isinstance(profile.continuation, ProspectiveRosterContinuation)
        commissioned = {row['request']['cohort'] for row in _records(directory / 'cases')
                        if count_carried or not row.get('retained')}
        return _uncommissioned_controls(commissioned)

    def available_mechanism_draft(self, directory: Path) -> ControlRecovery | None:
        continuation = self.prospective_continuation
        if continuation is None or any(row.get('recovered_from') for row in _records(directory / 'cases')):
            return None
        return continuation[1]

    def first_control_recovery(self, directory: Path) -> ControlRecovery | None:
        if self.standalone_completion and not any(not row.get('retained') for row in _records(directory / 'cases')):
            return self.standalone_completion[1]
        return None

    def commit_round(self, round_plan: RoundPlan) -> dict:
        if self.plan.spec.standalone_execution:
            raise ValueError('This grant executes the retained standalone round without reopening its design')
        if self.plan.spec.precommitment:
            commitment = self.precommitment_record(round_plan)
            return {'round_id': round_plan.round_id, 'digest': commitment['digest'],
                    'scientific_review': 'pending', 'precommitment_recorded': True}
        policy = self.plan.spec.rsi_study
        if policy and policy.live:
            if policy.live.retry_untested_round:
                raise ValueError('This recovery grant permits only the retained untested intervention')
            if policy.live.decision_continuation:
                raise ValueError('The decision checkpoint does not open a scientific round')
            if policy.live.confirmed_execution:
                raise ValueError('Confirmed execution can only open the owner-approved sealed round')
            if policy.live.campaign:
                from .rsi_campaign import require_selection

                require_selection(self.directory, round_plan)
        return self._commit_round(round_plan)

    def precommitment_record(self, round_plan: RoundPlan) -> dict:
        policy = self.plan.spec.precommitment
        if policy is None:
            raise ValueError('The study has no precommitment checkpoint')
        self._check_round_contract(round_plan)
        self._check_judge_allowance(round_plan)
        self._check_designs(round_plan)
        cohort_counts = {control: sum(row.minimum for row in round_plan.cohorts if row.control == control)
                         for control in (False, True)}
        if round_plan.exploratory or cohort_counts != {False: 2, True: 2}:
            raise ValueError('Precommit two mechanism histories and two comparable control histories')
        if round_plan.judge_calls > CHECKPOINT_JUDGMENTS_PER_ARM or round_plan.run_seconds > 1800:
            raise ValueError('The planned Evaluation allows at most twelve judge calls and thirty minutes per arm')
        if not round_plan.guardrails.minimum_false_positive_removals:
            raise ValueError('A benefit claim needs a precommitted correct false-positive removal requirement')
        count = _allocation(round_plan)
        cases = Budget(attempts=count * policy.planning_case.attempts, usd=count * policy.planning_case.usd)
        needed = cases + self._paired_budget(round_plan)
        if not needed.fits(policy.planning_budget):
            raise ValueError('The proposed contrast exceeds the hypothetical downstream planning envelope')
        value = round_plan.model_dump(mode='json')
        return {'plan': value, 'digest': value_digest(value), 'planning_requirement': needed.model_dump(mode='json'),
                'scientific_review': 'pending', 'dispatch_authorized': False}

    @cached_property
    def inherited_research(self) -> dict:
        from .rsi_continuation import decision_history

        policy = self.plan.spec.rsi_study
        assert policy and policy.live and policy.live.decision_continuation and policy.live.baseline_recovery
        return decision_history(policy.live.baseline_recovery.source_root, policy.live.decision_continuation)

    def _commit_round(self, round_plan: RoundPlan, *, retain: bool = True) -> dict:
        directory = self._round_dir(round_plan)
        path = directory / 'plan.json'
        proposed = round_plan.model_dump(mode='json')
        digest = value_digest(proposed)
        if path.exists():
            retained = read_record(path)
            if retained['plan'] != proposed or retained['digest'] != digest:
                raise ValueError('The precommitted round cannot be replaced')
            return {'round_id': round_plan.round_id, 'digest': digest}
        if _open_rounds(self.directory):
            raise ValueError('Close the current round before committing a follow-up')
        self._check_round_contract(round_plan)
        policy = self.plan.spec.rsi_study
        if policy is not None and policy.live is not None:
            live = policy.live
            if live.campaign and round_plan.round_id.startswith('repair-'):
                raise ValueError('Use a round ID outside the reserved coding recovery prefix')
            if len(list((self.directory / 'rounds').glob('*/plan.json'))) >= live.max_rounds:
                raise CapacityError('The fixed development comparison ceiling has been reached')
            if round_plan.judge_calls != live.judge_calls_per_architecture or round_plan.run_seconds != live.evaluation_seconds:
                raise ValueError('Use the frozen fixed-benchmark judge and Evaluation time envelopes')
        self._check_judge_allowance(round_plan)
        case_budget = self._planned_case_budget()
        execution = self._paired_budget(round_plan)
        needed = execution + self.plan.interpretation + case_budget
        if policy is None:
            self._check_designs(round_plan)
            balances = provider_available(self.root, self.plan)
            required = self.plan.provider_capacity(deepseek=execution, openrouter=case_budget,
                                                   reasoning=self.plan.interpretation)
            if balances is not None and not required.fits(balances):
                raise CapacityError('The provider ceilings cannot protect Case Generation, paired Evaluation and interpretation')
        else:
            if policy.mode == 'fixed':
                snapshot = self.fixed_snapshot()
                if (len(round_plan.cohorts) != 1 or _allocation(round_plan) != len(snapshot.roster)
                        or round_plan.cohorts[0].minimum != len(snapshot.roster)):
                    raise ValueError('Fixed mode uses every Case in the owner-pinned development roster')
            coding = study_implementation_budget(policy)
            needed += coding
            balances = provider_available(self.root, self.plan)
            required = rsi_protection(self.plan, execution + coding, coding, openrouter=case_budget,
                                      reasoning=self.plan.interpretation)
            if balances is None or not required.fits(balances):
                raise CapacityError('The provider ceilings cannot protect implementation, paired Evaluation and interpretation')
            _verify_committed_promotions(self.root, self.directory, self.plan)
            lineage = round_lineage(self.root, self.directory, self.plan, round_plan)
            if policy.live is not None:
                comparator = research_runtime(self.root, self.directory, self.plan, lineage['comparator'])
                assert policy.fixed_snapshot is not None
                report = verified_comparator(self.root, policy.fixed_snapshot, comparator)
                require_feasible_thresholds(round_plan.outcome, round_plan.guardrails, report, lineage['comparator'])
        if not needed.fits(available(self.root, self.plan)):
            raise CapacityError('The study cannot protect the required work and interpretation')
        commitment = {'plan': proposed, 'digest': digest}
        if policy is not None:
            commitment['lineage'] = value_digest(lineage)
            if retain:
                put_record(directory / 'lineage.json', lineage)
        if not retain:
            return commitment
        put_record(path, commitment)
        return {'round_id': round_plan.round_id, 'digest': digest,
                'protected_evaluation': execution.model_dump(mode='json')}

    def _check_round_contract(self, round_plan: RoundPlan) -> None:
        if _allocation(round_plan) > self.plan.spec.desired_cases:
            raise ValueError('The round allocation exceeds the desired benchmark size')
        policy = self.plan.spec.rsi_study
        if (policy is None) != (round_plan.intervention is None):
            raise ValueError('Use the experiment contract authorized by the study grant')

    def _check_judge_allowance(self, round_plan: RoundPlan) -> None:
        policy = self.plan.spec.rsi_study
        needs_judge = (policy is not None or round_plan.outcome.metric != 'graph_f1'
                       or round_plan.guardrails.evidence is not None)
        if (policy is not None or not round_plan.exploratory) and needs_judge and round_plan.judge_calls == 0:
            raise ValueError('Precommit a semantic judge allowance for controlled Evaluation')

    def commission(self, action: Commission) -> dict:
        if self.plan.spec.precommitment:
            raise ValueError('The precommitment checkpoint cannot commission Cases')
        if self.plan.spec.rsi_study is not None and self.plan.spec.rsi_study.mode == 'fixed':
            raise ValueError('Fixed mode uses the pinned development Cases and cannot commission Cases')
        directory, round_plan = self._round(action)
        path = directory / 'cases' / f'{action.slot}.json'
        if path.exists():
            retained = read_record(path)
            if retained['request'] != action.model_dump(mode='json'):
                raise ValueError('A retained Case slot cannot be reassigned')
            return {'case_id': retained['case_id'], 'slot': action.slot}
        self._require_unsealed(directory)
        if _active_children(self.directory):
            raise ValueError('Inspect, continue or cancel the active child before commissioning another Case')
        cohort = next((item for item in round_plan.cohorts if item.name == action.cohort), None)
        if cohort is None:
            raise ValueError('Commission in a precommitted cohort')
        eligibility = _records(directory / 'eligibility')
        profile = self.plan.spec.standalone_execution
        if profile:
            if isinstance(profile.continuation, ProspectiveRosterContinuation) and action.objective != 'relationship_coverage':
                raise ValueError('Fresh commissions must match the retained relationship-coverage objective')
            if not self._standalone_cases(directory, round_plan).attempts:
                raise CapacityError('The retained standalone commission allowance is exhausted')
            assessed = {row['case_id'] for row in eligibility}
            if any(row['disposition'] == 'admitted' and row['case_id'] not in assessed
                   for row in _records(directory / 'completed-cases')):
                raise ValueError('Record the eligible or ineligible disposition for the last admitted Case first')
        if sum(row['eligible'] and row['cohort'] == cohort.name for row in eligibility) >= cohort.count:
            raise ValueError('The planned cohort allocation is already fulfilled')

        recovery = self.first_control_recovery(directory)
        if recovery and (action.cohort, action.brief, action.objective) != (recovery.cohort, recovery.brief, recovery.objective):
            raise ValueError('The first commission is bound to the retained Control D draft and brief')
        if self.prospective_continuation:
            controls = self.outstanding_control_commissions(directory)
            if controls and action.cohort not in controls:
                raise ValueError('Commission each outstanding control before spending authority on Mechanism B')
            candidate = self.prospective_continuation[1]
            if candidate and action.brief == candidate.brief:
                if (action.cohort, action.objective) != (candidate.cohort, candidate.objective):
                    raise ValueError('The retained draft is bound to its original Mechanism B cohort and objective')
                recovery = self.available_mechanism_draft(directory)
                if recovery is None:
                    raise ValueError('The retained Mechanism B draft may be recovered once')
        case_plan = self._case_plan(action, round_plan, recovery=recovery)
        key = self._operation_key(action.round_id, f'case-{action.slot}')
        downstream = self._paired_budget(round_plan)
        cases = (self._standalone_cases(directory, round_plan, next_commission=True)
                 if self.plan.spec.standalone_execution
                 else self._protected_controls(round_plan, eligibility, cohort.name))
        coding = self._pending_coding(round_plan) if round_plan.intervention is not None else Budget()
        needed = downstream + self.plan.interpretation + cases + coding
        bound = _case_budget(case_plan.request.limits)
        protected_providers = self.plan.provider_capacity(openrouter=cases, deepseek=downstream + coding,
                                                          reasoning=self.plan.interpretation)
        authority = reserve_capacity(self.root, key, case_plan.digest, bound, protected=needed, kind='case',
                                     protected_providers=protected_providers)
        expected = native_operation_identity('case', key)
        record = {'case_id': expected, 'request': action.model_dump(mode='json'), 'operation': key}
        if recovery and self.prospective_continuation:
            record['recovered_from'] = recovery.case_id
        self._retain_submission_intent(directory, 'case', action.slot, case_plan.digest, record)
        identity = submit_case(self.root, case_plan, request_key=key, authority=authority)
        if identity != expected:
            raise JournalIntegrityError('Native Case submission changed its operation identity')
        put_record(path, record)
        self.pending[identity] = dispatch_case(self.root, identity, self.case_provider, executor=self.executor)
        return {'case_id': identity, 'slot': action.slot, 'state': 'submitted',
                'reserved': bound.model_dump(mode='json')}

    def case_progress(self, action: Slot) -> dict:
        record = self._case(action)
        status = case_status(self.root, record['case_id'])
        if status['state'] == 'terminal':
            return self._retain_completed_case(action, record, case_result(self.root, record['case_id']))
        return {'case_id': record['case_id'], **{key: status[key] for key in ('state', 'attempts')}}

    def terminal_case_to_settle(self, round_id: str) -> Slot | None:
        """Find native terminal Case work whose Coordinator settlement is still due."""
        action = RoundRef(round_id=round_id)
        directory, _ = self._round(action)
        for slot in _round_pending_cases(directory):
            pending = Slot(round_id=round_id, slot=slot)
            if case_status(self.root, self.case_identifier(pending))['state'] == 'terminal':
                return pending
        return None

    def await_case(self, action: Slot) -> dict:
        directory, _ = self._round(action)
        record = self._case(action)
        if (directory / 'completed-cases' / f'{action.slot}.json').exists():
            return read_record(directory / 'completed-cases' / f'{action.slot}.json')
        identity = record['case_id']
        if case_status(self.root, identity)['state'] == 'terminal':
            self.pending.pop(identity, None)
            return self._retain_completed_case(action, record, case_result(self.root, identity))
        future = self.pending.get(identity)
        if future is None:
            self.check_dispatch()
            future = dispatch_case(self.root, identity, self.case_provider, executor=self.executor)
        result = future.result()
        self.pending.pop(identity, None)
        return self._retain_completed_case(action, record, result)

    def cancel_commission(self, action: Slot) -> dict:
        cancel_case(self.root, self._case(action)['case_id'])
        return self.await_case(action)

    def assess_case(self, decision: Eligibility) -> dict:
        directory, _ = self._round(decision)
        self._require_unsealed(directory)
        record = self._case(decision)
        proof = case_with_custody(self.root, record['case_id'])
        self._retain_completed_case(decision, record, proof)
        standalone = self.plan.spec.standalone_execution
        _verify_eligibility(decision, proof, standalone=standalone is not None,
                            decision_context=bool(standalone and standalone.decision_context))
        if standalone and standalone.continuation and decision.eligible and proof.admission:
            others = [case_with_custody(self.root, row['case_id']).admission
                      for row in _records(directory / 'eligibility') if row['eligible'] and row['slot'] != decision.slot]
            if any(other and _documentary_identity(other) == _documentary_identity(proof.admission) for other in others):
                raise ValueError('This documentary history is already enrolled in the continuation')
        value = {**decision.model_dump(mode='json'), 'case_id': proof.case_id,
                 'cohort': record['request']['cohort'], 'native_disposition': proof.disposition}
        put_record(directory / 'eligibility' / f'{decision.slot}.json', value)
        return value

    def evaluate(self, action: RoundRef) -> dict:
        if self.plan.spec.precommitment:
            raise ValueError('The precommitment checkpoint cannot execute Evaluation')
        directory, plan = self._round(action)
        if (directory / 'result.json').exists():
            return round_summary(read_record(directory / 'result.json'))
        if (directory / 'closed.json').exists():
            if (directory / 'parent-gate.json').is_file() and not read_record(directory / 'parent-gate.json')['allowed']:
                return read_record(directory / 'closed.json')
            raise ValueError('The round already closed without evaluation')
        if active_rsi_jobs(self.directory):
            raise ValueError('Reconcile active RSI admission before starting another evaluation')
        outstanding = _round_active_children(directory)
        if any(child['kind'] == 'case' for child in outstanding):
            raise ValueError('Reconcile outstanding Cases before evaluation')
        if plan.intervention is not None:
            return self._evaluate_rsi(directory, plan)
        if not (directory / 'snapshot.json').exists():
            self.check_dispatch()
        snapshot = self._freeze_snapshot(directory, plan)
        baseline = self._run_arm(directory, plan, snapshot, 'baseline')
        if baseline is None:
            return self.run_progress(RunRef(round_id=plan.round_id, arm='baseline'))
        profile = self.plan.spec.standalone_execution
        if profile and profile.matching:
            bound_parent = read_record(directory / 'baseline-run.json')['run_id']
            verified_parent = verify_evaluation(self.root, bound_parent).model_dump(mode='json')
            if verified_parent != baseline:
                raise JournalIntegrityError('Coordinator parent result differs from canonical Evaluation')
            gate = _prospective_gate(self.root, directory, snapshot, verified_parent, profile.matching)
            put_record(directory / 'parent-gate.json', gate)
            if not gate['allowed']:
                return self.close_round(CloseRound(round_id=plan.round_id, rationale=' '.join(gate['reasons'])))
        if baseline['graph_state'] != 'complete' or baseline['state'] == 'cancelled':
            raise ValueError('The baseline is incomplete or cancelled; inspect or close this round')
        treatment = self._run_arm(directory, plan, snapshot, 'treatment', parent=baseline['run_id'])
        if treatment is None:
            return self.run_progress(RunRef(round_id=plan.round_id, arm='treatment'))
        result = round_result(self.root, plan, snapshot, baseline['run_id'], treatment['run_id'])
        result['precommitment'] = value_digest(plan.model_dump(mode='json'))
        result['cohorts'] = _cohort_membership(directory)
        result['commissioning'] = _commissioning(directory)
        if profile := self.plan.spec.standalone_execution:
            result['scientific_result'] = research_result(self.root, result, plan, profile)
        put_record(directory / 'result.json', result)
        return round_summary(result)

    @cached_property
    def fixed_failure_profile(self) -> dict:
        from .rsi_diagnostics import development_failure_profile

        return development_failure_profile(self)

    def initial_fixed_baseline(self) -> None:
        policy = self.plan.spec.rsi_study
        if policy is None or policy.live is None:
            return
        if not isinstance(self.rsi_graphs, LiveGraphTransport):
            raise ValueError('The trusted live graph transport is unavailable')
        if (self.directory / 'terminal.json').exists():
            return
        baseline = baseline_runtime(policy)
        directory = self.directory / 'fixed-baseline'
        from .rsi_open_cycle import inherited

        carried = inherited(self.directory, self.plan)
        if carried:
            put_record(directory / 'baseline-result.json', _verified_fixed_baseline(self.root, self.directory, self.plan))
        elif not (directory / 'baseline-result.json').exists():
            cache = architecture_directory(self.root, baseline)
            if not (cache / 'run.json').exists():
                self._require_time_for_run(policy.live.evaluation_seconds)
            record = evaluate_architecture(self.root, self.plan, self.fixed_snapshot(), baseline,
                self.rsi_graphs, check_dispatch=self.check_dispatch,
                should_stop_dispatch=self.should_stop_dispatch)
            put_record(directory / 'baseline-run.json', record)
            put_record(directory / 'baseline-result.json', read_record(cache / 'result.json'))
        report = _verified_fixed_baseline(self.root, self.directory, self.plan)
        if (report['state'] != 'complete' or report['evidence_state'] not in ('complete', 'complete_with_failures')
                or not any(case['outcome'] == 'scored' for case in report['cases'])):
            reason = report['execution_stop'] or 'No usable canonical baseline result'
            raise BaselineEvaluationError(
                f"Independent baseline Evaluation {report['state']} (Evidence {report['evidence_state']}): {reason}")

    def _evaluate_rsi(self, directory: Path, plan: RoundPlan) -> dict:
        policy = self.plan.spec.rsi_study
        assert policy is not None
        if policy.live is None and (not isinstance(self.rsi_graphs, GraphTransport) or self.judge is None):
            raise ValueError('RSI requires protected graph execution and a semantic judge')
        lineage = _retained_lineage(directory)
        seal = _round_implementation(self.root, self.directory, self.plan, plan, lineage)
        admissible = seal is not None and (
            policy.live.allows_measurement(seal) if policy.live and policy.live.evaluates_before_review
            else seal.disposition == 'passed')
        if not admissible:
            raise ValueError('Paired Evaluation requires an eligible sealed implementation')
        assert seal is not None
        if policy.live and policy.live.confirmed_execution and policy.live.confirmed_execution.resume_before_coding:
            require_candidate_review(directory, self.plan, seal)
        baseline = research_runtime(self.root, self.directory, self.plan, lineage['comparator'])
        if policy.live and policy.live.evaluates_before_review:
            from .rsi_rounds import measurement_runtime

            treatment = measurement_runtime(self.directory, plan.round_id, policy, seal)
        else:
            treatment = admitted_runtime(self.root, self.directory, self.plan, seal.candidate)
        digest = self._freeze_snapshot(directory, plan)
        snapshot = verify_snapshot(self.root, digest)
        pair = ProtectedPair(snapshot=digest, baseline=baseline, treatment=treatment,
                             commitment=read_record(directory / 'plan.json')['digest'])
        if policy.live is not None:
            return self._settle_live_round(directory, plan, snapshot, pair, lineage)
        assert isinstance(self.rsi_graphs, GraphTransport)
        results = {}
        for label in ('baseline', 'treatment'):
            retained = directory / f'{label}-result.json'
            if retained.exists():
                results[label] = read_record(retained)
                continue
            self._require_time_for_run(plan.run_seconds)
            result = evaluate_arm(self.root, directory, pair, snapshot, self.plan, plan, label,
                self._operation_key(plan.round_id, label), required=self.plan.interpretation,
                judge_bound=_evaluation_budget(0, plan.judge_calls), transport=self.rsi_graphs,
                judge=self._invoke_judge, check_dispatch=self.check_dispatch)
            if result.evidence_state == 'pending' and not result.execution_stop:
                return self.run_progress(RunRef(round_id=plan.round_id, arm=label))
            results[label] = self._retain_completed_run(directory, label, self._operation_key(plan.round_id, label), result)
            if label == 'baseline' and result.state != 'complete':
                raise ValueError('The protected baseline Evaluation is incomplete')
        comparison = _rsi_result(self.root, directory, self.plan, plan, digest,
                                 results['baseline']['run_id'], results['treatment']['run_id'], lineage)
        put_record(directory / 'result.json', comparison)
        return round_summary(comparison)

    def _settle_live_round(self, directory: Path, plan: RoundPlan, snapshot, pair: ProtectedPair,
                           lineage: dict) -> dict:
        if not isinstance(self.rsi_graphs, LiveGraphTransport):
            raise ValueError('The trusted live graph transport is unavailable')
        from .rsi_open_cycle import inherited_comparator

        carried = inherited_comparator(self.root, self.plan, pair.baseline.candidate)
        comparator_dir = architecture_directory(self.root, pair.baseline)
        if carried is None and not (comparator_dir / 'result.json').exists():
            raise ValueError('Settle the frozen comparator before testing a candidate')
        comparator = carried['record'] if carried else read_record(comparator_dir / 'run.json')
        comparator_result = carried['result'] if carried else read_record(comparator_dir / 'result.json')
        candidate_dir = architecture_directory(self.root, pair.treatment)
        if not (candidate_dir / 'run.json').exists():
            policy = self.plan.spec.rsi_study
            confirmed = policy and policy.live and policy.live.confirmed_execution
            self._require_time_for_run(plan.run_seconds * (2 if confirmed else 1))
        treatment = evaluate_architecture(self.root, self.plan, snapshot, pair.treatment, self.rsi_graphs,
            pair=pair, round_id=plan.round_id, comparator=comparator, treatment=plan.hypothesis.contrast,
            check_dispatch=self.check_dispatch, should_stop_dispatch=self.should_stop_dispatch)
        put_record(directory / 'baseline-run.json', comparator | {'pair': pair.digest})
        put_record(directory / 'treatment-run.json', treatment)
        put_record(directory / 'baseline-result.json', comparator_result)
        put_record(directory / 'treatment-result.json', read_record(candidate_dir / 'result.json'))
        comparison = _rsi_result(self.root, directory, self.plan, plan, snapshot.digest,
                                 comparator['run_id'], treatment['run_id'], lineage)
        policy = self.plan.spec.rsi_study
        if policy and policy.live and policy.live.evaluates_before_review:
            comparison = _measurement_only(comparison)
        put_record(directory / 'result.json', comparison)
        return round_summary(comparison)

    def promote_candidate(self, action: PromoteCandidate) -> dict:
        policy = self.plan.spec.rsi_study
        if policy is None:
            raise ValueError('The study grant has no architecture promotion authority')
        if policy.live and policy.live.confirmed_execution:
            raise ValueError('The confirmed experiment has no promotion authority')
        if _open_rounds(self.directory):
            raise ValueError('Settle the active round before changing the incumbent')
        directory, plan = self._round(RoundRef(round_id=action.round_id))
        _verify_committed_promotions(self.root, self.directory, self.plan)
        result = _verified_rsi_round(self.root, directory, self.plan, plan)
        lineage = result['lineage']
        seal = _round_implementation(self.root, self.directory, self.plan, plan, lineage)
        if seal is None or result['promotion_eligibility'] != 'eligible':
            raise ValueError('Promotion requires eligible paired incumbent evidence')
        event = promotion_event(plan.round_id, result, lineage, seal, action.rationale)
        events = sorted((self.directory / 'promotions').glob('*.json'))
        for path in events:
            retained = read_record(path)
            if retained['round_id'] == plan.round_id:
                put_record(path, event)
                return event
        if incumbent(self.directory, policy) != lineage['incumbent']:
            raise ValueError('The paired comparator is no longer the current incumbent')
        put_record(self.directory / 'promotions' / f'{len(events):06d}.json', event)
        return event

    def run_progress(self, action: RunRef) -> dict:
        directory, _ = self._round(action)
        identifier = read_record(directory / f'{action.arm}-run.json')['run_id']
        status = evaluation_status(self.root, identifier)
        return {'run_id': identifier, 'state': status['state'], 'arm': action.arm,
                'graph_state': status.get('graph_state')}

    def cancel_run(self, action: RunRef) -> dict:
        directory, _ = self._round(action)
        record = read_record(directory / f'{action.arm}-run.json')
        cancel_evaluation(self.root, record['run_id'])
        result = verify_evaluation(self.root, record['run_id'])
        self._retain_completed_run(directory, action.arm, record['operation'], result)
        return self.run_progress(action)

    def close_round(self, action: CloseRound) -> dict:
        directory, _ = self._round(action)
        policy = self.plan.spec.rsi_study
        if policy is not None and policy.live is not None and _fixed_evaluation_pending(self.directory):
            raise ValueError('Resume the active fixed Evaluation with evaluate using its open round_id before closing')
        if (directory / 'result.json').exists() or _round_active_children(directory):
            raise ValueError('Retain evaluated results and reconcile any active native work first')
        closure = {'verdict': 'inconclusive', 'reason': action.rationale, 'commissioning': _commissioning(directory)}
        if policy and policy.live and policy.live.campaign:
            closure['hypothesis_disposition'] = 'untested'
            from .rsi_rfi import unresolved_for_round

            closure['implementation_status'] = ('specification_unresolved'
                if unresolved_for_round(self.directory, action.round_id) else 'operational_failure')
        if policy and policy.live and (policy.live.retry_untested_round or policy.live.confirmed_execution):
            if policy.live.retry_untested_round and self.pending_recovery_operation() != 'close_round':
                raise ValueError('Complete the authorized implementation and any eligible paired Evaluation before closing')
            admission = verify_implementation(self.root, self.directory, self.plan, key=job_key(action.round_id)).implementation
            closure['hypothesis_disposition'] = 'untested'
            closure['implementation_status'] = ('admission_failed' if admission and admission.trusted_tests
                                                else 'execution_failed')
        put_record(directory / 'closed.json', closure)
        return closure

    def _run_arm(self, directory: Path, plan: RoundPlan, snapshot: str, label: str,
                 *, parent: str | None = None) -> dict | None:
        result_path = directory / f'{label}-result.json'
        if result_path.exists():
            return read_record(result_path)
        design = plan.baseline if label == 'baseline' else plan.treatment
        assert design is not None and plan.baseline is not None and plan.treatment is not None
        case_count = len(inspect_snapshot(self.root, snapshot).roster)
        judgments, donors = _assessment_policy(directory, plan.judge_calls, parent)
        arm_budget = _arm_budget(design, case_count, judgments)
        requires_parent = _design_row(design)['upstream'] is not None
        request = EvaluationRequest(snapshot=snapshot, design=design.id, design_version=design.version,
                                    execution_mode='live', max_usd=arm_budget.usd, task_cap=self.plan.spec.attempts,
                                    seconds=plan.run_seconds, judge_calls=judgments, reuse_from=donors,
                                    stop_on_unavailable=parent is not None and self.prospective_continuation is not None,
                                    upstream_run_id=parent if requires_parent else None)
        native = preflight_evaluation(self.root, request)
        key = self._operation_key(plan.round_id, label)
        bound = Budget(attempts=native.run.max_calls, usd=native.maximum_usd)
        remaining_arm = _arm_budget(plan.treatment, case_count, plan.judge_calls) if parent is None else Budget()
        protected = self.plan.interpretation + remaining_arm
        protected_providers = self.plan.provider_capacity(deepseek=remaining_arm, reasoning=self.plan.interpretation)
        comparison = None
        if parent:
            changes = [ConfigurationChange(path='design', before=f'{plan.baseline.id}@{plan.baseline.version}',
                                           after=f'{plan.treatment.id}@{plan.treatment.version}')]
            if requires_parent:
                changes.append(ConfigurationChange(path='upstream_run', before=None, after=parent))
            incumbent = EvaluationPlan.model_validate(read_record(self.root / parent / 'v5-binding.json'))
            comparison = freeze_comparison(self.root, ComparisonPlan.model_validate({
                'incumbent': parent, 'candidate': native, 'intended_treatment': plan.hypothesis.contrast,
                'comparison_kind': _comparison_kind(plan), 'permitted_differences': changes,
                'operational_differences': operational_changes(incumbent, native),
                **({'evidence_pairing': 'exact-parent-v1'} if self.plan.spec.standalone_execution else {}),
            }))
        if not (directory / f'{label}-run.json').exists():
            self._require_time_for_run(plan.run_seconds)
        authority = reserve_capacity(self.root, key, native.digest, bound, protected=protected, kind='evaluation',
                                     protected_providers=protected_providers)
        expected = native_operation_identity('evaluation', key)
        record = {'run_id': expected, 'operation': key, 'usd_ceiling': str(request.max_usd),
                  'plan_digest': native.digest, 'comparison': comparison}
        self._retain_submission_intent(directory, 'evaluation', label, native.digest, record)
        identity = submit_evaluation(self.root, native, request_key=key, comparison=comparison, authority=authority)
        if identity != expected:
            raise JournalIntegrityError('Native Evaluation submission changed its operation identity')
        put_record(directory / f'{label}-run.json', record)
        self.check_dispatch()
        progress = evaluation_status(self.root, identity)
        if progress['state'] == 'pending':
            self._require_time_for_run(plan.run_seconds)
        result = continue_evaluation(self.root, identity, self._invoke_candidate,
                                     judge=self._invoke_judge if self.judge else None, api_key=self.api_key,
                                     max_new_graph_attempts=plan.graph_checkpoint_attempts,
                                     parent_should_stop=self.should_stop_dispatch)
        self.check_dispatch()
        if result.state == 'partial' and not result.execution_stop:
            return None
        return self._retain_completed_run(directory, label, key, result)

    def _require_time_for_run(self, seconds: int) -> None:
        remaining = (self.deadline - datetime.now(timezone.utc)).total_seconds()
        if remaining < seconds + 1:
            raise CapacityError('The native Run window exceeds the remaining study deadline')

    def _retain_completed_run(self, directory: Path, label: str, key: str, result: EvaluationResult) -> dict:
        calls = result.operations['graph_attempts']
        judgment_calls = result.operations['attempts'] - calls
        settle_capacity(self.root, key, _evaluation_budget(calls, judgment_calls))
        value = result.model_dump(mode='json')
        put_record(directory / f'{label}-result.json', value)
        return value

    def _invoke_candidate(self, request):
        self.check_dispatch()
        return self.candidate(request)

    def _invoke_judge(self, *args, **kwargs):
        self.check_dispatch()
        assert self.judge is not None
        return self.judge(*args, **kwargs)

    def _retain_completed_case(self, action: Slot, record: dict, result: CaseResult) -> dict:
        directory = self._round_dir(action)
        if not record.get('retained'):
            settle_case_capacity(self.root, record['operation'])
        value = _completed_case_record(self.plan, result)
        put_record(directory / 'completed-cases' / f'{action.slot}.json', value)
        return value

    def protected_capacity(self, *, exclude_implementation: bool = False) -> Budget:
        if self.plan.spec.precommitment or self.plan.spec.coding_only_root:
            return Budget()
        open_rounds = _open_rounds(self.directory)
        if not open_rounds:
            return self._prospective_capacity()
        directory = open_rounds[0]
        plan = read_round_plan(directory)
        case, evaluation = self._round_capacity(directory, plan)
        coding = Budget() if exclude_implementation else self._pending_coding(plan)
        return case + evaluation + coding

    def protected_providers(self, *, exclude_implementation: bool = False, interpretation: bool = True,
                            reasoning_extra: Budget = Budget()) -> ProviderLimits | None:
        policy = self.plan.spec.rsi_study
        if policy is None:
            if not self.plan.spec.standalone_execution:
                return None
            rounds = _open_rounds(self.directory)
            case, evaluation = self._round_capacity(rounds[0], read_round_plan(rounds[0])) if rounds else (Budget(), Budget())
            reasoning = self.plan.interpretation if interpretation else Budget()
            return self.plan.provider_capacity(openrouter=case, deepseek=evaluation, reasoning=reasoning + reasoning_extra)
        rounds = _open_rounds(self.directory)
        case, evaluation, coding = self._planned_case_budget(), Budget(), Budget()
        if not rounds and policy.live is not None:
            coding = study_implementation_budget(policy)
            evaluation = architecture_budget(self.plan)
        if rounds:
            directory = rounds[0]
            plan = read_round_plan(directory)
            case, evaluation = self._round_capacity(directory, plan)
            if not exclude_implementation:
                coding = self._pending_coding(plan)
        reasoning = self.plan.interpretation if interpretation else Budget()
        return rsi_protection(self.plan, evaluation + coding, coding, openrouter=case,
                              reasoning=reasoning + reasoning_extra)

    def _round_capacity(self, directory: Path, plan: RoundPlan) -> tuple[Budget, Budget]:
        policy = self.plan.spec.rsi_study
        if policy is not None and policy.live is not None:
            return Budget(), architecture_budget(self.plan)
        selected = directory / 'snapshot.json'
        case_count = len(read_record(selected)['cases']) if selected.exists() else _allocation(plan)
        evaluation = Budget()
        for label, design in (('baseline', plan.baseline), ('treatment', plan.treatment)):
            key = self._operation_key(plan.round_id, label)
            if not (self.directory / 'capacity' / f'{key}.json').exists():
                evaluation += _evaluation_budget(0, plan.judge_calls) if design is None else _arm_budget(
                    design, case_count, plan.judge_calls)
        if selected.exists() or (self.plan.spec.rsi_study is not None and self.plan.spec.rsi_study.mode == 'fixed'):
            return Budget(), evaluation
        if self.plan.spec.standalone_execution:
            return self._standalone_cases(directory, plan), evaluation
        return self._next_round_case_capacity(directory, plan), evaluation

    def _standalone_cases(self, directory: Path, plan: RoundPlan, *, next_commission: bool = False) -> Budget:
        profile = self.plan.spec.standalone_execution
        assert profile is not None
        membership = _cohort_membership(directory)
        if all(len(membership.get(cohort.name, [])) == cohort.count for cohort in plan.cohorts):
            return Budget()
        fresh = sum(not row.get('retained') for row in _records(directory / 'cases'))
        remaining = max(0, profile.maximum_commissions - fresh - int(next_commission))
        case = self.plan.spec.commissioning_policy().limits
        return Budget(attempts=case.attempts * remaining, usd=case.max_usd * remaining)

    def _planned_case_budget(self) -> Budget:
        policy = self.plan.spec.rsi_study
        if policy is not None and policy.mode == 'fixed':
            return Budget()
        return _case_budget(self.plan.spec.commissioning_policy().limits)

    def _pending_coding(self, plan: RoundPlan) -> Budget:
        policy = self.plan.spec.rsi_study
        if policy is None or (self.directory / 'capacity' / f'{job_key(plan.round_id)}.json').exists():
            return Budget()
        return study_implementation_budget(policy)

    def _next_round_case_capacity(self, directory: Path, plan: RoundPlan) -> Budget:
        decisions = _records(directory / 'eligibility')
        pending = _round_pending_cases(directory)
        if pending:
            case = read_record(directory / 'cases' / f'{pending[0]}.json')
            return self._protected_controls(plan, decisions, case['request']['cohort'])

        assessed = {row['case_id'] for row in decisions}
        admitted = {row['case_id'] for row in _records(directory / 'completed-cases')
                    if row['disposition'] == 'admitted' and row['case_id'] not in assessed}
        if admitted:
            # The Coordinator can assess this admission before reserving another Case.
            control_names = {cohort.name for cohort in plan.cohorts if cohort.control}
            if any(row['case_id'] in admitted and row['request']['cohort'] in control_names
                   for row in _records(directory / 'cases')):
                return Budget()
            return self._protected_controls(plan, decisions, '')

        if any(sum(row['eligible'] and row['cohort'] == cohort.name for row in decisions) < cohort.minimum
               for cohort in plan.cohorts):
            return _case_budget(self.plan.spec.commissioning_policy().limits)
        return Budget()

    def _prospective_capacity(self) -> Budget:
        if self.plan.spec.standalone_execution:
            return Budget()  # The sole round is opened from the retained plan before reasoning begins.
        policy = self.plan.spec.rsi_study
        if policy is not None:
            if policy.live is not None:
                return architecture_budget(self.plan) + study_implementation_budget(policy)
            return self._planned_case_budget()
        available_designs = {(row['design']['id'], row['design']['version'])
                             for row in discover_designs() if row['supported_on_v5']}
        workers = sorted((get_agent_design(design.id, version=design.version).workers_per_extraction
                          for design in self.plan.spec.permitted_designs
                          if (design.id, design.version) in available_designs), reverse=True)
        histories = self.plan.spec.desired_cases
        judges = 2 * histories if self.plan.spec.require_preservation else 0
        return _case_budget(self.plan.spec.commissioning_policy().limits) + _evaluation_budget(sum(workers[:2]) * histories, judges)

    def await_active_case(self) -> dict | None:
        for directory in _open_rounds(self.directory):
            slots = _round_pending_cases(directory)
            if slots:
                return self.await_case(Slot(round_id=directory.name, slot=slots[0]))
        return None

    def _retain_submission_intent(self, directory: Path, kind: str, label: str, digest: str, record: dict) -> None:
        if self.plan.spec.arh_runner == 'langgraph':
            put_record(directory / 'submission-intents' / f'{record["operation"]}.json',
                       {'kind': kind, 'label': label, 'digest': digest, 'binding': record})

    def reconcile_terminal(self) -> None:
        policy = self.plan.spec.rsi_study
        if policy is not None and policy.live is not None:
            reconcile_live_graphs(self.root)
            for record_path in (self.directory / 'fixed-evaluations').glob('*/run.json'):
                if not (record_path.parent / 'result.json').exists():
                    record = read_record(record_path)
                    cancel_evaluation(self.root, record['run_id'])
                    assessment = verify_evaluation(self.root, record['run_id'])
                    settle_architecture(self.root, record_path.parent, record, assessment)
        for directory in _open_rounds(self.directory):
            for slot in _round_pending_cases(directory):
                action = Slot(round_id=directory.name, slot=slot)
                record = self._case(action)
                identity = record['case_id']
                future = self.pending.pop(identity, None)
                result = future.result() if future else continue_case(self.root, identity, self.case_provider)
                self._retain_completed_case(action, record, result)
            for arm in ('baseline', 'treatment'):
                path = directory / f'{arm}-run.json'
                if path.exists() and not (directory / f'{arm}-result.json').exists():
                    self.cancel_run(RunRef(round_id=directory.name, arm=arm))

    def _case_plan(self, action: Commission, plan: RoundPlan, *, recovery: ControlRecovery | None = None):
        hypothesis = CaseHypothesis(question=plan.hypothesis.contrast, capability=plan.hypothesis.mechanism,
                                    expected_observation=plan.hypothesis.prediction,
                                    disconfirming_observation=plan.hypothesis.disconfirmation)
        policy = self.plan.spec.commissioning_policy()
        limits = policy.limits
        if action.extended_resources:
            if self.plan.spec.extended_case_limits is None:
                raise ValueError('The owner grant has no extended Case envelope')
            limits = self.plan.spec.extended_case_limits
        return preflight_case(policy.model_copy(update={
            'hypothesis': hypothesis, 'documentary_brief': action.brief, 'objective': action.objective,
            'limits': limits, **({'reflection_draft': recovery.draft} if recovery else {}),
        }))

    def fixed_snapshot(self):
        policy = self.plan.spec.rsi_study
        assert policy is not None and policy.fixed_snapshot is not None
        snapshot = verify_snapshot(self.root, policy.fixed_snapshot)
        if (snapshot.selection.purpose == 'untouched' or not snapshot.weight.numerator
                or any(case.visibility != 'development' for case in load_cases(self.root, snapshot))):
            raise ValueError('Fixed RSI requires qualified development Cases')
        return snapshot

    def _freeze_snapshot(self, directory: Path, plan: RoundPlan) -> str:
        path = directory / 'snapshot.json'
        if self.plan.spec.rsi_study is not None and self.plan.spec.rsi_study.mode == 'fixed':
            snapshot = self.fixed_snapshot()
            put_record(path, {'digest': snapshot.digest, 'cases': [key for key, _ in snapshot.roster],
                              'precommitment': value_digest(plan.model_dump(mode='json'))})
            return snapshot.digest
        rows = _records(directory / 'eligibility')
        selected = []
        for cohort in plan.cohorts:
            cases = [row['case_id'] for row in rows if row['eligible'] and row['cohort'] == cohort.name]
            if not cohort.minimum <= len(cases) <= cohort.count:
                raise ValueError(f'Cohort {cohort.name} has not achieved its precommitted allocation')
            selected.extend(cases)
        profile = self.plan.spec.standalone_execution
        if profile and profile.continuation:
            admissions = [case_with_custody(self.root, case_id).admission for case_id in selected]
            if len(selected) != 4 or any(admission is None for admission in admissions) or len({
                    _documentary_identity(admission) for admission in admissions if admission is not None}) != 4:
                raise JournalIntegrityError('Continuation requires four independently admitted documentary histories')
        if path.exists():
            retained = read_record(path)
            if retained['cases'] != selected or retained['precommitment'] != value_digest(plan.model_dump(mode='json')):
                raise JournalIntegrityError('Experimental eligibility or the round commitment changed after publication')
            return retained['digest']
        snapshot = publish_snapshot(self.root, SnapshotSelection(
            case_ids=tuple(selected), rationale=plan.hypothesis.contrast,
            purpose='exploratory' if plan.exploratory else 'targeted_diagnostic'))
        put_record(path, {'digest': snapshot.digest, 'cases': selected,
                          'precommitment': value_digest(plan.model_dump(mode='json'))})
        return snapshot.digest

    def _round_dir(self, action: RoundRef) -> Path:
        return self.directory / 'rounds' / action.round_id

    def _round(self, action: RoundRef) -> tuple[Path, RoundPlan]:
        directory = self._round_dir(action)
        return directory, read_round_plan(directory)

    def case_identifier(self, action: Slot) -> str:
        return self._case(action)['case_id']

    def _case(self, action: Slot) -> dict:
        directory, _ = self._round(action)
        return read_record(directory / 'cases' / f'{action.slot}.json')

    def _operation_key(self, round_id: str, operation: str) -> str:
        return _operation_key(self.plan, round_id, operation)

    def _check_designs(self, plan: RoundPlan) -> None:
        assert plan.baseline is not None and plan.treatment is not None
        if any(design not in self.plan.spec.permitted_designs for design in (plan.baseline, plan.treatment)):
            raise ValueError('Choose designs permitted by the owner grant')
        if _design_row(plan.baseline)['upstream']:
            raise ValueError('This paired tool requires a fresh-input incumbent; consider a different feasible contrast')
        treatment = _design_row(plan.treatment)
        upstream = treatment['upstream']
        if (plan.guardrails.minimum_false_positive_removals is not None or
                plan.guardrails.maximum_true_positive_removals is not None):
            if not upstream or plan.treatment.id != 'parallel-discovery-reflector':
                raise ValueError('Removal guardrails require an exact-edge child of its comparison parent')
        if upstream and (upstream['design'], upstream['version']) != (plan.baseline.id, plan.baseline.version):
            raise ValueError('The incumbent must be the treatment’s required upstream design')
        if self.plan.spec.require_preservation and not plan.exploratory:
            guards = plan.guardrails
            if (guards.maximum_true_positive_removals != 0 or guards.maximum_new_unavailable != 0
                or guards.evidence is None or guards.evidence.minimum_delta < 0):
                raise ValueError('This grant requires preservation of supported edges, Evidence and graph delivery')

    def _paired_budget(self, plan: RoundPlan) -> Budget:
        if plan.intervention is not None:
            policy = self.plan.spec.rsi_study
            if policy is not None and policy.live is not None:
                return architecture_budget(self.plan)
            return _evaluation_budget(0, 2 * plan.judge_calls)
        assert plan.baseline is not None and plan.treatment is not None
        return _arm_budget(plan.baseline, _allocation(plan), plan.judge_calls) + _arm_budget(
            plan.treatment, _allocation(plan), plan.judge_calls)

    def _protected_controls(self, plan: RoundPlan, decisions: list[dict], commissioning: str) -> Budget:
        controls = [group for group in plan.cohorts if group.control]
        if any(group.name == commissioning for group in controls):
            return Budget()
        outstanding = any(sum(row['eligible'] and row['cohort'] == group.name for row in decisions) < group.minimum
                          for group in controls)
        # Work is serial. Protect the next control path and recalculate after its settled Case.
        return _case_budget(self.plan.spec.commissioning_policy().limits) if outstanding else Budget()

    @staticmethod
    def _require_unsealed(directory: Path) -> None:
        if any((directory / name).exists() for name in ('snapshot.json', 'closed.json', 'result.json')):
            raise ValueError('The round is already sealed or closed')


def _case_budget(limits: Limits) -> Budget:
    return Budget(attempts=limits.attempts, usd=limits.max_usd)


def _completed_case_record(plan: StudyPlan, result: CaseResult) -> dict:
    value: dict = {'case_id': result.case_id, 'state': 'terminal', 'disposition': result.disposition,
                   'reason': result.reason, 'criteria': [item.model_dump(mode='json') for item in result.criteria]}
    case_policy = plan.spec.case_policy
    if (case_policy and case_policy.coordination and case_policy.coordination.version == 'pcg-v5-objective-v2'
            and result.objective_outcome):
        value['objective_outcome'] = result.objective_outcome.model_dump(mode='json')
    return value


def _allocation(plan: RoundPlan) -> int:
    return sum(cohort.count for cohort in plan.cohorts)


def _design_row(design: Design) -> dict:
    for row in discover_designs():
        if (row['design']['id'], row['design']['version']) == (design.id, design.version) and row['supported_on_v5']:
            return row
    raise ValueError(f'{design.id} v{design.version} is unavailable for native v5 Evaluation')


def _assessment_policy(directory: Path, judge_calls: int, parent: str | None) -> tuple[int, tuple[str, ...]]:
    if not parent or not judge_calls:
        return judge_calls, ()
    result = read_record(directory / 'baseline-result.json')
    operations = result['operations']
    if operations['attempts'] == operations['graph_attempts']:
        return judge_calls, ()
    # The shared task allows one dispatch per semantic pair. A settled parent can donate its receipts.
    if result['state'] == 'complete' and result['evidence_state'] in ('complete', 'complete_with_failures'):
        return judge_calls, (parent,)
    return 0, ()


def _evaluation_budget(graph: int, judges: int) -> Budget:
    return Budget(attempts=graph + judges, usd=graph * _GRAPH_DOLLARS + judges * _JUDGE_DOLLARS)


def _arm_budget(design: Design, cases: int, judges: int) -> Budget:
    graph = cases * get_agent_design(design.id, version=design.version).workers_per_extraction
    return _evaluation_budget(graph, judges)


def _comparison_kind(plan: RoundPlan) -> str:
    assert plan.baseline is not None and plan.treatment is not None
    stages = [get_agent_design(item.id, version=item.version).stages for item in (plan.baseline, plan.treatment)]
    return 'controlled_intervention' if _design_row(plan.treatment)['upstream'] or stages[0] == stages[1] else 'complete_architectures'


def _verify_eligibility(decision: Eligibility, result: CaseResult, *, standalone: bool = False,
                        decision_context: bool = False) -> None:
    if decision.eligible and (result.admission is None or not decision.evidence):
        raise ValueError('Eligibility requires an independent Case admission and documentary citations')
    if standalone and decision.eligible:
        if (result.admission is None or not result.admission.reference.proofs
                or result.objective_outcome is None or result.objective_outcome.status != 'completed'):
            raise ValueError('The retained cohort requires formal Evidence and a completed construction objective')
    sources = {source.id: source.text for source in result.admission.reference.sources} if result.admission else {}
    for index, citation in enumerate(decision.evidence):
        if not citation.quote.strip() or citation.quote not in sources.get(citation.source_id, ''):
            if decision_context:
                if citation.source_id not in sources:
                    raise ToolValidationError('assess_case', field=f'evidence.{index}.source_id', code='unknown_source',
                                              message=f'Choose an exact Source ID: {", ".join(sources)}.')
                raise ToolValidationError('assess_case', field=f'evidence.{index}.quote', code='nonverbatim_quote',
                    message=f'Copy a nonblank verbatim passage from {citation.source_id}. Use inspect_case if its text is missing.')
            raise ValueError('Eligibility evidence must quote the qualified Sources verbatim')


def _open_rounds(directory: Path) -> list[Path]:
    return [path for path in sorted((directory / 'rounds').glob('*'))
            if (path / 'plan.json').exists() and not any((path / name).exists() for name in ('result.json', 'closed.json'))]


def read_round_plan(directory: Path) -> RoundPlan:
    record = read_record(directory / 'plan.json')
    if value_digest(record['plan']) != record['digest']:
        raise JournalIntegrityError('The round plan differs from its precommitment')
    return RoundPlan.model_validate(record['plan'])


def _cohort_membership(directory: Path) -> dict[str, list[str]]:
    membership: dict[str, list[str]] = {}
    for row in _records(directory / 'eligibility'):
        if row['eligible']:
            membership.setdefault(row['cohort'], []).append(row['case_id'])
    return membership


def _prospective_gate(root: Path, directory: Path, snapshot: str, parent: dict, matching: ProspectiveMatching) -> dict:
    objectives = {}
    for row in _records(directory / 'eligibility'):
        if row['eligible']:
            commission = read_record(directory / 'cases' / f'{row["slot"]}.json')
            objectives[row['case_id']] = commission['request']['objective']
    return parent_gate(root, snapshot, parent, _cohort_membership(directory), objectives, matching)


def _uncommissioned_controls(commissioned: set[str]) -> tuple[str, ...]:
    return tuple(cohort for cohort in COHORTS[2:] if cohort not in commissioned)


def _round_pending_cases(directory: Path) -> list[str]:
    return [path.stem for path in sorted((directory / 'cases').glob('*.json'))
            if not (directory / 'completed-cases' / path.name).exists()]


def _round_active_children(directory: Path) -> list[dict]:
    cases = [{'kind': 'case', 'id': read_record(directory / 'cases' / f'{slot}.json')['case_id']}
             for slot in _round_pending_cases(directory)]
    runs = [{'kind': 'evaluation', 'id': read_record(directory / f'{label}-run.json')['run_id']}
            for label in ('baseline', 'treatment') if (directory / f'{label}-run.json').exists()
            and not (directory / f'{label}-result.json').exists()]
    return cases + runs


def implementation_jobs(directory: Path) -> tuple[str, ...]:
    return tuple(sorted(path.name for path in directory.glob(f'{RSI_IMPLEMENTATION}*') if path.is_dir()))


def investigation_jobs(directory: Path) -> tuple[str, ...]:
    return tuple(sorted(path.name for path in directory.glob('rsi-investigation-*') if path.is_dir()))


def _fixed_evaluation_pending(directory: Path) -> list[dict]:
    semantic = [{'kind': 'evaluation', 'id': read_record(path)['run_id']}
                for path in sorted((directory / 'fixed-evaluations').glob('*/run.json'))
                if not (path.parent / 'result.json').exists()]
    graphs = [{'kind': 'rsi_graph', 'id': path.parent.name}
              for path in sorted(directory.glob('rsi-graph-*/request.json'))
              if not (directory / 'settled' / f'{path.parent.name}.json').exists()]
    return graphs + semantic


def _active_children(directory: Path) -> list[dict]:
    native = [child for round_dir in _open_rounds(directory) for child in _round_active_children(round_dir)]
    native.extend(_fixed_evaluation_pending(directory))
    native.extend({'kind': 'rsi_implementation', 'id': key}
                  for key in implementation_jobs(directory) if implementation_active(directory, key))
    native.extend({'kind': 'rsi_investigation', 'id': key}
                  for key in investigation_jobs(directory) if implementation_active(directory, key))
    return native + active_rsi_jobs(directory)


def _commissioning(directory: Path) -> dict:
    return {'cases': _records(directory / 'completed-cases'), 'eligibility': _records(directory / 'eligibility')}


def study_status(root: Path) -> dict[str, Any]:
    plan, _ = open_grant(root)
    directory = study_directory(root)
    remaining = available(root, plan)
    terminal = directory / 'terminal.json'
    status: dict[str, Any] = {'study': plan.digest, 'terminal': read_record(terminal) if terminal.exists() else None,
            'budget': {'attempts_used': plan.spec.attempts - remaining.attempts,
                       'usd_used': str(plan.spec.max_usd - remaining.usd),
                       'attempts_remaining': remaining.attempts, 'usd_remaining': str(remaining.usd)},
            'rounds': sorted(path.name for path in (directory / 'rounds').glob('*')),
            'round_progress': {path.name: {'eligibility': _records(path / 'eligibility'),
                                          'commissioning': _records(path / 'completed-cases'),
                                          'verdict': (read_record(path / 'result.json')['verdict']
                                                      if (path / 'result.json').exists() else None)}
                               for path in (directory / 'rounds').glob('*') if (path / 'plan.json').exists()},
            'open_rounds': [path.name for path in _open_rounds(directory)], 'active_children': _active_children(directory)}
    if plan.spec.standalone_execution:
        providers = provider_available(root, plan)
        status['standalone_execution'] = {
            'profile': plan.spec.standalone_execution.profile,
            'precommitment': plan.spec.standalone_execution.precommitment,
            'remaining_by_provider': providers.model_dump(mode='json') if providers else None,
            'research_verdict': next((read_record(path)['scientific_result'].get('verdict')
                                      for path in (directory / 'rounds').glob('*/result.json')), None),
        }
    if plan.spec.precommitment and (directory / 'precommitment.json').is_file():
        commitment = read_record(directory / 'precommitment.json')
        status['precommitment'] = {key: commitment[key] for key in ('digest', 'scientific_review', 'dispatch_authorized')}
    policy = plan.spec.rsi_study
    if policy is not None:
        candidates = []
        for key in implementation_jobs(directory):
            path = directory / key / 'result.json'
            if path.exists():
                seal = read_record(path)['implementation']
                if seal:
                    candidates.append({key: seal[key] for key in ('candidate', 'parent', 'disposition')})
        providers = provider_available(root, plan)
        status['rsi'] = {'mode': policy.mode, 'baseline': policy.baseline, 'incumbent': incumbent(directory, policy),
                         'candidates': candidates, 'fixed_snapshot': policy.fixed_snapshot,
                         'remaining_by_provider': providers.model_dump(mode='json') if providers else None}
        if policy.live is not None:
            status['rsi']['incumbent_scope'] = 'provisional_development'
            baseline = directory / 'fixed-baseline' / 'baseline-result.json'
            if baseline.exists():
                report = read_record(baseline)
                status['rsi']['fixed_baseline'] = {key: report[key] for key in (
                    'graph_f1', 'evidence_adjusted_f1', 'state', 'evidence_state')}
    return status


def _operation_key(plan: StudyPlan, round_id: str, operation: str) -> str:
    return value_digest([plan.digest, round_id, operation])[:32]


def reconcile_interrupted_submissions(root: Path, plan: StudyPlan) -> None:
    """Restore Coordinator bindings for submitted children before stopping dispatch."""
    if not plan.spec.standalone_execution:
        return
    coordinator = study_directory(root)
    directory = coordinator / 'rounds' / plan.standalone_round().round_id
    for path in (directory / 'submission-intents').glob('*.json'):
        intent = read_record(path)
        kind, label, record = intent['kind'], intent['label'], intent['binding']
        if kind == 'case':
            action = Commission.model_validate(record['request'])
            if (action.round_id, action.slot) != (directory.name, label):
                raise JournalIntegrityError('Interrupted Case submission differs from its Coordinator slot')
            operation = _operation_key(plan, directory.name, f'case-{action.slot}')
            target = directory / 'cases' / f'{action.slot}.json'
        elif kind == 'evaluation' and label in ('baseline', 'treatment'):
            operation = _operation_key(plan, directory.name, label)
            target = directory / f'{label}-run.json'
        else:
            raise JournalIntegrityError('Unknown interrupted native submission')
        hold = read_record(coordinator / 'capacity' / f'{operation}.json')
        if (path.stem != operation or record['operation'] != operation or hold['kind'] != kind
                or hold['grant'] != plan.digest or hold['digest'] != intent['digest']):
            raise JournalIntegrityError('Interrupted submission differs from its native capacity hold')
        if target.exists():
            if read_record(target) != record:
                raise JournalIntegrityError('Native submission changed its retained Coordinator binding')
            continue
        if _recover_submitted_child(root, plan, kind, operation, record, hold):
            put_record(target, record)

def _recover_submitted_child(root: Path, owner: StudyPlan, kind: str, operation: str, record: dict, hold: dict) -> bool:
    identity = native_operation_identity(kind, operation)
    digest = hold['digest']
    _, approval = open_grant(root)
    authority = LiveAuthority(plan_digest=digest, task_cap=owner.spec.attempts, approval_reference=approval,
                              staged_completion=owner.spec.staged_case_capacity)
    if kind == 'case':
        binding = root / 'v5-cases' / identity / 'submission.json'
        if not binding.is_file():
            return False
        native = read_record(binding)
        plan = CasePlan.model_validate(native['plan'])
        bound = Budget.model_validate(hold['bound'])
        authority = authority.model_copy(update={'case_capacity': CaseCapacity(
            operation=operation, attempts=bound.attempts, usd=bound.usd)})
        if (record['case_id'] == identity and native['plan_digest'] == plan.digest == digest
                and LiveAuthority.model_validate(native['authority']) == authority):
            return submit_case(root, plan, request_key=operation, authority=authority) == identity
    else:
        binding = root / identity / 'v5-binding.json'
        if not binding.is_file():
            return False
        native_plan = EvaluationPlan.model_validate(read_record(binding))
        if (record['run_id'] == identity and record['plan_digest'] == native_plan.digest == digest
                and Decimal(record['usd_ceiling']) == native_plan.request.max_usd):
            return submit_evaluation(root, native_plan, request_key=operation,
                                     comparison=record['comparison'], authority=authority) == identity
    raise JournalIntegrityError('Interrupted native submission differs from the retained operation identity')



def cancel_study(root: Path, *, owner: bool = True, settle_implementation: bool = True) -> None:
    directory = study_directory(root)
    if owner:
        put_record(directory / 'cancel.json', {'reason': 'owner_cancelled'})
    if active_rsi_jobs(directory):
        cancel_rsi_jobs(root, directory)
    if settle_implementation:
        plan, _ = open_grant(root)
        for key in (*implementation_jobs(directory), *investigation_jobs(directory)):
            reconcile_implementation(root, directory, plan, key=key)
    if owner:
        plan, _ = open_grant(root)
        if plan.spec.arh_runner == 'langgraph' and plan.spec.standalone_execution:
            # Stop admission with the marker before waiting for worker custody.
            with locked(directory / '.worker.lock'):
                reconcile_interrupted_submissions(root, plan)
                _cancel_native_children(root, directory)
            return
    _cancel_native_children(root, directory)


def _cancel_native_children(root: Path, directory: Path) -> None:
    for child in _active_children(directory):
        if child['kind'] in {'rsi_implementation', 'rsi_investigation', 'rsi_graph'}:
            continue
        cancel = cancel_case if child['kind'] == 'case' else cancel_evaluation
        cancel(root, child['id'])


def _retained_lineage(directory: Path) -> dict:
    lineage = read_record(directory / 'lineage.json')
    if read_record(directory / 'plan.json').get('lineage') != value_digest(lineage):
        raise JournalIntegrityError('The round lineage differs from its precommitment')
    return lineage


def _round_implementation(root: Path, directory: Path, owner, plan: RoundPlan, lineage: dict):
    policy = owner.spec.rsi_study
    assert policy is not None
    from .rsi_rounds import selected_job

    key = selected_job(directory, plan.round_id, policy)
    path = directory / key / 'grant.json'
    if path.exists():
        verify_intervention_grant(path, policy, plan, lineage)
    if not (directory / key / 'result.json').exists():
        return None
    return verify_implementation(root, directory, owner, key=key).implementation


def _rsi_result(root: Path, path: Path, owner, plan: RoundPlan, snapshot: str,
                baseline: str, treatment: str, lineage: dict) -> dict:
    policy = owner.spec.rsi_study
    assert policy is not None
    result = round_result(root, plan, snapshot, baseline, treatment)
    seal = _round_implementation(root, path.parent.parent, owner, plan, lineage)
    baseline_run = read_record(path / 'baseline-run.json')
    treatment_run = read_record(path / 'treatment-run.json')
    pair = (read_protected_pair(root, treatment_run['pair']) if policy.live is not None
            else protected_pair(root, read_rsi_publication(root, baseline_run['publication'])))
    admissible = seal is not None and (
        policy.live.allows_measurement(seal) if policy.live and policy.live.evaluates_before_review
        else seal.disposition == 'passed')
    if (pair is None or seal is None or not admissible
            or pair.baseline.candidate != lineage['comparator'] or pair.treatment.candidate != seal.candidate
            or pair.snapshot != snapshot or pair.commitment != read_record(path / 'plan.json')['digest']
            or pair.digest != treatment_run['pair'] or pair.digest != baseline_run['pair']
            or baseline != baseline_run['run_id'] or treatment != treatment_run['run_id']):
        raise JournalIntegrityError('Paired Evaluation differs from the precommitted round and admitted Candidate')
    result['precommitment'] = pair.commitment
    result['cohorts'] = ({plan.cohorts[0].name: [key for key, _ in verify_snapshot(root, snapshot).roster]}
                         if policy.mode == 'fixed' else _cohort_membership(path))
    result['commissioning'] = _commissioning(path)
    result['lineage'] = lineage
    result['candidate'] = seal.candidate
    result['evidence_scope'] = 'fixed_development' if policy.mode == 'fixed' else 'fresh_commissioned'
    if policy.live and policy.live.evaluates_before_review:
        from .rsi_rounds import measurement_runtime

        if pair.treatment != measurement_runtime(path.parent.parent, plan.round_id, policy, seal):
            raise JournalIntegrityError('The paired result does not match the exact measurement runtime')
        if policy.live.measures_failed_diagnostics:
            from .rsi_rounds import implementation_diagnostics, selected_job

            base = path.parent.parent
            key = selected_job(base, plan.round_id, policy)
            result['implementation_diagnostics'] = implementation_diagnostics(base / key / 'trusted-tests.json', seal)
    elif policy.live and policy.live.campaign:
        from .rsi_campaign_review import require_campaign_review

        require_campaign_review(root, path, owner, seal)
    if policy.live and policy.live.confirmed_execution:
        from .rsi_follow_on_checks import apply_confirmed_guardrails

        if policy.live.confirmed_execution.resume_before_coding:
            require_candidate_review(path, owner, seal)
        apply_confirmed_guardrails(result, policy.live.confirmed_execution.guardrails,
                                   read_rsi_publication(root, baseline_run['publication']).observations,
                                   read_rsi_publication(root, treatment_run['publication']).observations)
    result['promotion_eligibility'] = promotion_disposition(policy, result, lineage)
    if policy.live is not None:
        result['incumbent_scope'] = 'provisional_development'
        result['scientific_promotion'] = 'fresh_confirmation_required'
        sealed_baseline = _verified_fixed_baseline(root, path.parent.parent, owner)
        standing = _baseline_regression(sealed_baseline, result['comparison']['right'])
        result['standing_baseline_regression'] = standing
        if standing != 'pass' and result['promotion_eligibility'] == 'eligible':
            result['promotion_eligibility'] = 'ineligible' if standing == 'fail' else 'inconclusive'
    return result


def _verified_fixed_baseline(root: Path, directory: Path, owner: StudyPlan, *, publishing: bool = False) -> dict:
    policy = owner.spec.rsi_study
    assert policy is not None and policy.live is not None
    from .rsi_open_cycle import inherited

    baseline = directory / 'fixed-baseline'
    carried = inherited(directory, owner)
    if carried:
        retained = carried['baseline']
        result_path = baseline / 'baseline-result.json'
        if (baseline / 'baseline-run.json').exists() or (
                result_path.exists() and read_record(result_path) != retained):
            raise JournalIntegrityError('The inherited baseline differs from its native donor replay')
        return retained
    record = read_record(baseline / 'baseline-run.json')
    runtime = baseline_runtime(policy)
    report = verify_evaluation(root, record['run_id']).model_dump(mode='json')
    publication = read_rsi_publication(root, record['publication'])
    binding = EvaluationPlan.model_validate(read_record(root / record['run_id'] / 'v5-binding.json'))
    if (publication.admission != runtime_digest(runtime) or publication.snapshot != policy.fixed_snapshot
            or binding.request.protected_rsi_graph != record['publication'] or binding.request.rsi_pair):
        raise JournalIntegrityError('The independent baseline differs from the sealed architecture or roster')
    if not publishing and read_record(baseline / 'baseline-result.json') != report:
        raise JournalIntegrityError('The independent baseline differs from canonical replay')
    return report


def _measurement_only(result: dict, review: dict | None = None) -> dict:
    return {**result, 'verdict': 'inconclusive', 'hypothesis_disposition': 'untested',
            'intervention_success': 'inconclusive', 'promotion_eligibility': 'ineligible',
            'measurement_classification': 'exploratory' if review else 'awaiting_fidelity_review',
            'fidelity_review': review}


def _verified_rsi_round(root: Path, directory: Path, owner: StudyPlan, plan: RoundPlan) -> dict:
    retained = read_record(directory / 'result.json')
    lineage = _retained_lineage(directory)
    report = _rsi_result(root, directory, owner, plan, retained['snapshot'],
                         retained['baseline'], retained['treatment'], lineage)
    policy = owner.spec.rsi_study
    if not (policy and policy.live and policy.live.evaluates_before_review):
        if retained != report:
            raise JournalIntegrityError('Retained RSI result differs from canonical replay')
        return report
    if retained != _measurement_only(report):
        raise JournalIntegrityError('Retained RSI measurement differs from canonical replay')
    from .rsi_campaign_review import replay_review, require_campaign_review
    from .rsi_rounds import job_key

    base = directory.parent.parent
    measurement = read_record(directory / 'campaign-measurement.json')
    recovery = measurement['job'] == job_key(plan.round_id, recovery=True)
    review_path = directory / ('recovery-review.json' if recovery else 'initial-review.json')
    if not review_path.exists():
        return retained
    seal = _round_implementation(root, base, owner, plan, lineage)
    assert seal is not None
    review = replay_review(root, base, owner, directory, seal, measurement['cycle'], recovery, set())
    if review != read_record(review_path):
        raise JournalIntegrityError('Fidelity differs from the independently replayed decision')
    if not review or review['verdict'] != 'faithful':
        return _measurement_only(report, review)
    admission = directory / 'campaign-admission.json'
    if policy.live.measures_failed_diagnostics and seal.disposition != 'passed':
        if admission.exists():
            raise JournalIntegrityError('Implementation diagnostics did not qualify the candidate for promotion')
        return {**report, 'measurement_classification': 'faithful', 'fidelity_review': review,
                'promotion_eligibility': 'ineligible'}
    if not admission.exists():
        return retained
    require_campaign_review(root, directory, owner, seal)
    return {**report, 'measurement_classification': 'faithful', 'fidelity_review': review}


def _verify_committed_promotions(root: Path, directory: Path, owner: StudyPlan) -> None:
    policy = owner.spec.rsi_study
    assert policy is not None
    rounds = {}
    for event in _records(directory / 'promotions'):
        round_id = RoundRef(round_id=event['round_id']).round_id
        round_dir = directory / 'rounds' / round_id
        rounds[round_id] = _verified_rsi_round(root, round_dir, owner, read_round_plan(round_dir))
    from .rsi_open_cycle import inherited

    carried = inherited(directory, owner)
    _verify_promotions(directory, rounds, carried['campaign']['incumbent'] if carried else policy.baseline)


def _baseline_regression(baseline: dict, candidate: dict) -> str:
    """Apply standing non-regression on the whole frozen development roster."""
    if any(report['state'] != 'complete' for report in (baseline, candidate)):
        return 'inconclusive'
    missing = [sum(case['outcome'] != 'scored' for case in report['cases'])
               for report in (baseline, candidate)]
    if candidate['graph_f1'] < baseline['graph_f1'] or missing[1] > missing[0]:
        return 'fail'
    before, after = baseline['evidence_adjusted_f1'], candidate['evidence_adjusted_f1']
    if before is None or after is None:
        return 'inconclusive'
    return 'pass' if after >= before else 'fail'


def _verify_completed_roster(root: Path, directory: Path, enrollments: tuple[EnrolledCase, ...],
                             recovery: ControlRecovery) -> None:
    fresh = _verify_enrolled_roster(root, directory, enrollments)
    for index, row in enumerate(fresh):
        request = row['request']
        binding = read_record(root / 'v5-cases' / row['case_id'] / 'submission.json')['plan']['request']
        seed = binding.get('reflection_draft')
        if request['cohort'] != recovery.cohort or (index and seed is not None):
            raise JournalIntegrityError('Completion may commission only the remaining control and recover its draft once')
        if index == 0 and (seed != recovery.draft.model_dump(mode='json')
                           or (request['brief'], request['objective']) != (recovery.brief, recovery.objective)):
            raise JournalIntegrityError('Initial Control D commission differs from its authorized retained draft')


def _verify_enrolled_roster(root: Path, directory: Path, enrollments: tuple[EnrolledCase, ...]) -> list[dict]:
    records = _records(directory / 'cases')
    carried_ids = [row['case_id'] for row in records if row.get('retained')]
    if sorted(carried_ids) != sorted(item.result.case_id for item in enrollments):
        raise JournalIntegrityError('Completion changed the inherited roster')
    for item in enrollments:
        slot = item.binding.slot
        case_id = item.result.case_id
        descriptor = item.binding.admission.model_dump(mode='json')
        assert item.result.admission is not None
        if (read_record(directory / 'cases' / f'{slot}.json') != item.case_record
                or read_record(directory / 'eligibility' / f'{slot}.json') != item.eligibility
                or read_record(root / 'v5-retained-cases' / f'{case_id}.json') != descriptor
                or read_record(root / 'v5-admissions' / f'{case_id}.json') != item.result.admission.model_dump(mode='json')):
            raise JournalIntegrityError('Completion changed a previously enrolled history')
    return [row for row in records if not row.get('retained')]


def _verify_prospective_recovery(root: Path, directory: Path, enrolled: tuple[EnrolledCase, ...],
                                 draft: ControlRecovery | None) -> None:
    fresh = _verify_enrolled_roster(root, directory, enrolled)
    recovered = [row for row in fresh if row.get('recovered_from')]
    occupied = {row.eligibility['cohort'] for row in enrolled}
    vacancies = set(COHORTS) - occupied
    if (len(recovered) > int(draft is not None)
            or any(row['request']['cohort'] not in vacancies for row in fresh)
            or (draft is None and any(row['request']['objective'] != 'relationship_coverage' for row in fresh))):
        raise JournalIntegrityError('The continuation changed its experimental scope')
    commissioned = occupied.copy() if draft is None else set()
    for row in fresh:
        cohort = row['request']['cohort']
        if cohort == COHORTS[1] and _uncommissioned_controls(commissioned):
            raise JournalIntegrityError('The continuation commissioned Mechanism B before both controls')
        commissioned.add(cohort)
        binding = read_record(root / 'v5-cases' / row['case_id'] / 'submission.json')['plan']['request']
        if row.get('recovered_from'):
            request = row['request']
            if (draft is None or row['recovered_from'] != draft.case_id
                    or binding.get('reflection_draft') != draft.draft.model_dump(mode='json')
                    or (request['cohort'], request['brief'], request['objective']) != (draft.cohort, draft.brief, draft.objective)):
                raise JournalIntegrityError('Recovered Mechanism B differs from its original draft')
        elif binding.get('reflection_draft') is not None:
            raise JournalIntegrityError('A fresh commission cannot use an uncommitted retained draft')


def _verify_prospective_parent_gate(root: Path, directory: Path, grant: StudyPlan,
                                    arms: dict[str, EvaluationResult]) -> dict:
    profile = grant.spec.standalone_execution
    assert profile is not None and profile.matching is not None
    if 'baseline' not in arms or not (directory / 'parent-gate.json').is_file():
        raise JournalIntegrityError('Prospective Reflector dispatch lacks its sealed parent gate')
    parent = arms['baseline']
    snapshot = read_record(directory / 'snapshot.json')['digest']
    gate = _prospective_gate(root, directory, snapshot, parent.model_dump(mode='json'), profile.matching)
    if gate != read_record(directory / 'parent-gate.json'):
        raise JournalIntegrityError('The retained parent gate differs from canonical Evaluation replay')
    if 'treatment' in arms:
        child = arms['treatment']
        binding = EvaluationPlan.model_validate(read_record(root / child.run_id / 'v5-binding.json'))
        if (not gate['allowed'] or child.snapshot != snapshot or child.operations['upstream_run_id'] != parent.run_id
                or not binding.request.stop_on_unavailable):
            raise JournalIntegrityError('The Reflector child differs from its authorized exact parent gate')
    if not gate['allowed'] and (directory / 'closed.json').is_file():
        closure = read_record(directory / 'closed.json')
        if closure['verdict'] != 'inconclusive' or closure['reason'] != ' '.join(gate['reasons']):
            raise JournalIntegrityError('The recorded closure differs from the precommitted parent prerequisites')
    return gate


def verify_study(root: Path) -> dict:
    directory = study_directory(root)
    grant, _ = open_grant(root)
    if grant.spec.precommitment and any((directory / 'rounds').glob('*')):
        raise JournalIntegrityError('The checkpoint contains downstream execution custody')
    if grant.spec.coding_only_root and any(
            any((directory / stage).glob('*')) for stage in ('rounds', 'turns', 'promotions')):
        raise JournalIntegrityError('Coding-only replay contains work outside its implementation authority')
    policy = grant.spec.rsi_study
    live = policy.live if policy else None
    if live and live.retained_measurements:
        from .rsi_retained_measurement import verify_measurements

        return verify_measurements(root, grant)
    if live and live.retry_untested_round:
        from .rsi_baseline_recovery import retained_recovery_round

        assert live.baseline_recovery is not None
        _, source_record, source_lineage = retained_recovery_round(
            live.baseline_recovery.source_root, live.retry_untested_round)
        paths = list((directory / 'rounds').glob('*/plan.json'))
        expected = directory / 'rounds' / live.retry_untested_round.round_id / 'plan.json'
        if paths and (paths != [expected] or read_record(expected) != source_record
                      or _retained_lineage(expected.parent) != source_lineage):
            raise JournalIntegrityError('Replayed recovery differs from the original scientific commitment')
    if live and live.confirmed_execution:
        from .rsi_confirmed import confirmed_round

        plan, source_record, source_lineage = confirmed_round(grant, replay_decision=True)
        paths = list((directory / 'rounds').glob('*/plan.json'))
        expected = directory / 'rounds' / plan.round_id / 'plan.json'
        if ((paths and (paths != [expected] or read_record(expected) != source_record
                        or _retained_lineage(expected.parent) != source_lineage))
                or any((directory / 'promotions').glob('*.json'))):
            raise JournalIntegrityError('Confirmed experiment replay differs from its sealed scope')
    rounds = {}
    parent_gates = {}
    standalone = grant.spec.standalone_execution is not None
    standalone_round = None
    imported = None
    completion = None
    continuation = None
    if grant.spec.standalone_execution:
        profile = grant.spec.standalone_execution
        standalone_round = reviewed_round(profile)
        if standalone_round != grant.standalone_round():
            raise JournalIntegrityError('Replayed admission differs from the frozen study grant')
        imported = profile.retained_case
        completion = profile.completion.verify() if profile.completion else None
        continuation = profile.continuation.carried(profile.precommitment) if profile.continuation else None
        expected_admissions = ({item.binding.admission.case_id: item.binding.admission for item in completion[0]}
                               if completion else {})
        if imported:
            expected_admissions[imported.admission.case_id] = imported.admission
        if continuation:
            expected_admissions.update({item.result.case_id: item.binding.admission for item in continuation[0]})
        imports = {path.stem: read_record(path) for path in (root / 'v5-retained-cases').glob('*.json')}
        if imports and imports != {identity: entry.model_dump(mode='json') for identity, entry in expected_admissions.items()}:
            raise JournalIntegrityError('Retained Case custody differs from the continuation grant')
        if len(list((directory / 'capacity').glob('reason-*.json'))) > grant.spec.standalone_execution.reasoning_attempts:
            raise JournalIntegrityError('Standalone replay exceeds the reasoning allowance')
    for path in sorted((directory / 'rounds').glob('*')):
        if not (path / 'plan.json').exists():
            continue
        plan = read_round_plan(path)
        if standalone_round is not None and (path.name != standalone_round.round_id or plan != standalone_round):
            raise JournalIntegrityError('Standalone replay differs from the retained scientific commitment')
        if grant.spec.standalone_execution:
            commissioned_cases = _records(path / 'cases')
            fresh = sum(not row.get('retained') for row in commissioned_cases)
            if fresh > grant.spec.standalone_execution.maximum_commissions:
                raise JournalIntegrityError('Standalone replay exceeds the commissioned Case limit')
            carried = [row for row in commissioned_cases if row.get('retained')]
            if completion is not None:
                _verify_completed_roster(root, path, *completion)
            elif continuation is not None:
                _verify_prospective_recovery(root, path, *continuation)
            elif carried:
                if imported is None:
                    raise JournalIntegrityError('The standalone grant did not authorize a retained Case')
                prior_result, cohort = imported.verify()
                expected_case = {'case_id': prior_result.case_id, 'request': {'cohort': cohort}, 'retained': True}
                prior_path = path / 'cases' / f'{imported.original_slot}.json'
                catalog = root / 'v5-admissions' / f'{prior_result.case_id}.json'
                if (carried != [expected_case] or read_record(prior_path) != expected_case
                        or prior_result.admission is None
                        or read_record(catalog) != prior_result.admission.model_dump(mode='json')):
                    raise JournalIntegrityError('Retained commission does not match the original cohort and Case')
            elif imported is not None and (commissioned_cases or (path / 'snapshot.json').exists()):
                raise JournalIntegrityError('The retained Case disappeared from the continuation')
        cases = {}
        for item in _records(path / 'completed-cases'):
            proof = case_with_custody(root, item['case_id'], replay=True)
            if item != _completed_case_record(grant, proof):
                raise ValueError('Completed Case projection differs from native replay')
            cases[proof.case_id] = proof
        for row in _records(path / 'eligibility'):
            if standalone:
                slot = Slot(round_id=path.name, slot=row['slot'])
                commissioned = read_record(path / 'cases' / f'{slot.slot}.json')
                if row['case_id'] != commissioned['case_id'] or row['cohort'] != commissioned['request']['cohort']:
                    raise JournalIntegrityError('Standalone eligibility differs from its commissioned cohort')
            case = cases[row['case_id']]
            decision = {key: row[key] for key in Eligibility.model_fields}
            _verify_eligibility(Eligibility.model_validate(decision), case, standalone=standalone)
        lineage = None
        if plan.intervention is not None:
            lineage = _retained_lineage(path)
            _round_implementation(root, directory, grant, plan, lineage)
        replayed_arms = {}
        for label in ('baseline', 'treatment'):
            arm_run = path / f'{label}-run.json'
            arm_result = path / f'{label}-result.json'
            if not arm_run.exists():
                continue
            from .rsi_open_cycle import inherited_run

            run_record = read_record(arm_run)
            comparator = inherited_run(root, run_record['run_id']) if label == 'baseline' and lineage else None
            if comparator:
                if run_record != comparator['record'] | {'pair': run_record.get('pair')}:
                    raise JournalIntegrityError('Retained comparator binding differs from the donor')
                retained_arm = EvaluationResult.model_validate(comparator['result'])
            else:
                retained_arm = verify_evaluation(root, run_record['run_id'])
            replayed_arms[label] = retained_arm
            if arm_result.exists() and retained_arm.model_dump(mode='json') != read_record(arm_result):
                raise ValueError('Retained Evaluation arm differs from its native replay')
        if continuation and ((path / 'parent-gate.json').exists() or 'treatment' in replayed_arms):
            parent_gates[path.name] = _verify_prospective_parent_gate(root, path, grant, replayed_arms)
        result_path = path / 'result.json'
        if result_path.exists():
            retained = read_record(result_path)
            snapshot = verify_snapshot(root, retained['snapshot'])
            policy = grant.spec.rsi_study
            if policy is not None and policy.mode == 'fixed':
                if snapshot.digest != policy.fixed_snapshot or snapshot.selection.purpose == 'untouched':
                    raise JournalIntegrityError('The fixed development roster changed')
            elif {key for key, _ in snapshot.roster} != {row['case_id'] for row in _records(path / 'eligibility') if row['eligible']}:
                raise ValueError('Snapshot membership differs from documented experimental eligibility')
            if standalone:
                memberships = _cohort_membership(path)
                ordered = [case for cohort in plan.cohorts for case in memberships.get(cohort.name, [])]
                if ordered != [case for case, _ in snapshot.roster]:
                    raise JournalIntegrityError('Standalone snapshot order differs from the sealed cohort order')
                for arm in ('baseline', 'treatment'):
                    if retained[arm] != read_record(path / f'{arm}-run.json')['run_id']:
                        raise JournalIntegrityError('Standalone outcome differs from its bound Evaluation arms')
            if lineage is None:
                result = round_result(root, plan, snapshot.digest, retained['baseline'], retained['treatment'])
                result['precommitment'] = value_digest(plan.model_dump(mode='json'))
                result['cohorts'] = _cohort_membership(path)
                result['commissioning'] = _commissioning(path)
                if execution := grant.spec.standalone_execution:
                    result['scientific_result'] = research_result(root, result, plan, execution)
            else:
                result = _verified_rsi_round(root, path, grant, plan)
            if lineage is None and retained != result:
                raise ValueError('Retained research verdict differs from canonical replay')
            rounds[path.name] = result
        elif (path / 'closed.json').exists():
            rounds[path.name] = read_record(path / 'closed.json')
    recorded = verify_rsi_jobs(root, directory, grant) if grant.spec.rsi_recorded is not None else None
    status = study_status(root)
    settled = status['terminal'] is not None and status['terminal']['reason'] != 'integrity_stop'
    verify_capacity(root, grant, terminal=settled)
    notes = [read_record(path) for path in sorted((directory / 'turns').glob('*/research-note.json'))]
    if grant.spec.arh_runner == 'langgraph':
        from .arh_workflow import verify_scheduled_actions

        verify_scheduled_actions(directory, grant, status['terminal'])
    result = {'status': status, 'rounds': rounds, 'research_notes': notes}
    if parent_gates:
        result['parent_gates'] = parent_gates
    if grant.spec.precommitment:
        from .agent import verify_precommitment

        result['precommitment'] = verify_precommitment(root, directory, status)
    if live and live.decision_continuation:
        from .rsi_continuation import verify_decision

        result['recursive_decision'] = verify_decision(root, directory, grant)
    if recorded is not None:
        result['rsi_admissions'] = recorded
    for key in implementation_jobs(directory):
        if (directory / key / 'result.json').exists():
            implementation = verify_implementation(root, directory, grant, key=key).model_dump(mode='json')
            if key == RSI_IMPLEMENTATION:
                result['rsi_implementation'] = implementation
            else:
                result.setdefault('rsi_implementations', {})[key] = implementation
        elif settled and implementation_active(directory, key):
            raise JournalIntegrityError('Terminal study is missing its RSI implementation outcome')
    if grant.spec.rsi_study:
        from .rsi_open_cycle import continuation as open_cycle_profile, inherited, verify_open_cycle

        open_cycle = inherited(directory, grant)
        if open_cycle and value_digest(verify_open_cycle(grant)) != value_digest(open_cycle):
            raise JournalIntegrityError('The inherited campaign differs from independent donor replay')
        starting = open_cycle['campaign']['incumbent'] if open_cycle else grant.spec.rsi_study.baseline
        result['promotions'] = _verify_promotions(directory, rounds, starting)
        if grant.spec.rsi_study.live is not None:
            for run in (directory / 'fixed-evaluations').glob('*/run.json'):
                report = verify_evaluation(root, read_record(run)['run_id']).model_dump(mode='json')
                retained_path = run.parent / 'result.json'
                if retained_path.exists() and read_record(retained_path) != report:
                    raise JournalIntegrityError('Fixed Evaluation differs from canonical replay')
            baseline = directory / 'fixed-baseline'
            has_baseline_result = (baseline / 'baseline-result.json').exists()
            if (baseline / 'baseline-run.json').exists() or has_baseline_result:
                publishing = (grant.spec.rsi_runner == 'langgraph' and not has_baseline_result
                              and status['terminal'] is None and not status['rounds']
                              and not any((directory / 'turns').glob('*/request.json')))
                result['fixed_baseline'] = _verified_fixed_baseline(root, directory, grant, publishing=publishing)
        if live and live.campaign:
            from .rsi_campaign_replay import verify_campaign

            result['campaign'] = verify_campaign(root, grant, rounds, result['promotions'])
        if open_cycle:
            recovery_profile = open_cycle_profile(grant)
            assert recovery_profile is not None
            if set(rounds) & set(open_cycle['rounds']):
                raise JournalIntegrityError('A continued campaign repeated an original round identity')
            result['rounds'] = {**open_cycle['rounds'], **rounds}
            result['promotions'] = open_cycle['promotions'] + result['promotions']
            result['rsi_implementations'] = {**open_cycle['implementations'], **result.get('rsi_implementations', {})}
            result['fixed_baseline'] = open_cycle['baseline']
            result['operator_recovery'] = {'source_grant': recovery_profile.source_grant, 'source_seal': recovery_profile.source_seal,
                                           'source_revision': open_cycle['revision'], 'cycle': open_cycle['cycle']}
    return result


def _verify_promotions(directory: Path, rounds: dict, baseline: str) -> list[dict]:
    events = _records(directory / 'promotions')
    current = baseline
    for event in events:
        round_result = rounds.get(event['round_id'], {})
        if (round_result.get('promotion_eligibility') != 'eligible' or event['from'] != current
                or event['from'] != round_result['lineage']['incumbent']
                or event['to'] != round_result['candidate'] or event['evidence'] != value_digest(round_result)):
            raise JournalIntegrityError('Incumbent promotion differs from the verified experiment')
        current = event['to']
    return events

"""Translate a committed study into native Case and Evaluation operations."""

from collections.abc import Callable
from concurrent.futures import Executor, Future
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from private_client_graph.research.agent_designs import get_agent_design
from private_client_graph.research.benchmark_v5.case import (
    cancel_case, case_result, case_status, continue_case, dispatch_case, preflight_case, submit_case, verify_case,
)
from private_client_graph.research.benchmark_v5.comparison import (
    ComparisonPlan, ConfigurationChange, freeze_comparison,
)
from private_client_graph.research.benchmark_v5.contracts import CaseResult, Hypothesis as CaseHypothesis, Limits
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, EvaluationResult, cancel_evaluation, continue_evaluation, discover_designs, evaluation_status,
    preflight_evaluation, submit_evaluation, verify_evaluation,
)
from private_client_graph.research.benchmark_v5.providers import CaseProvider, OpenRouter, Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.snapshot import (
    SnapshotSelection, inspect_snapshot, publish_snapshot, verify_snapshot,
)
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.evidence_stage import (
    AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, AGENT_PEAK_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT,
    JUDGE_PRICING, _maximum,
)
from private_client_graph.research.execution import Provider
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import Judge

from .authority import (
    RSI_IMPLEMENTATION, Budget, CapacityError, Design, available, dispatch_deadline, open_grant, reserve_capacity,
    settle_capacity, study_ledger, verify_capacity,
)
from .contracts import CloseRound, Commission, Eligibility, RoundPlan, RoundRef, RunRef, Slot
from .outcomes import round_result, round_summary
from .rsi_contracts import RsiAdmissionRequest, RsiImplementationDispatch
from .rsi_implementation import (
    ImplementationTransport, dispatch_implementation, implementation_active, reconcile_implementation, verify_implementation,
)
from .rsi_operations import active_rsi_jobs, admit_recorded_rsi, cancel_rsi_jobs, verify_rsi_jobs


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
                 rsi_transport: ImplementationTransport | None = None):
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
        self.pending: dict[str, Future[CaseResult]] = {}

    def check_dispatch(self) -> None:
        if (self.directory.parent / 'v5-tool-integrity-stop.json').exists():
            raise JournalIntegrityError('Native Case Generation recorded a shared integrity stop')
        if (self.directory / 'cancel.json').exists():
            raise CapacityError('The owner cancelled the study')
        if datetime.now(timezone.utc) >= self.deadline:
            raise CapacityError('The study deadline has passed')

    def admit_rsi(self, action: RsiAdmissionRequest) -> dict:
        if any(child['kind'] != 'recorded_rsi' for child in _active_children(self.directory)):
            raise ValueError('Reconcile active native work before an RSI admission')
        result = admit_recorded_rsi(self.root, self.directory, self.plan, action,
                                    protected=self.plan.interpretation + self.protected_capacity(),
                                    check_dispatch=self.check_dispatch)
        return result.model_dump(mode='json')

    def implement_rsi(self, _action: RsiImplementationDispatch) -> dict:
        if self.rsi_transport is None:
            raise ValueError('The trusted RSI implementation transport is unavailable')
        if any(child['kind'] != 'rsi_implementation' for child in _active_children(self.directory)):
            raise ValueError('Reconcile active native work before RSI implementation')
        outcome = dispatch_implementation(self.root, self.directory, self.plan, self.rsi_transport,
            protected=self.plan.interpretation + self.protected_capacity(), check_dispatch=self.check_dispatch)
        return outcome.model_dump(mode='json')

    def commit_round(self, round_plan: RoundPlan) -> dict:
        directory = self._round_dir(round_plan)
        path = directory / 'plan.json'
        proposed = round_plan.model_dump(mode='json')
        digest = value_digest(proposed)
        commitment = {'plan': proposed, 'digest': digest}
        if path.exists():
            put_record(path, commitment)
            return {'round_id': round_plan.round_id, 'digest': digest}
        if _open_rounds(self.directory):
            raise ValueError('Close the current round before committing a follow-up')
        if _allocation(round_plan) > self.plan.spec.desired_cases:
            raise ValueError('The round allocation exceeds the desired benchmark size')
        needs_judge = round_plan.outcome.metric != 'graph_f1' or round_plan.guardrails.evidence is not None
        if not round_plan.exploratory and needs_judge and round_plan.judge_calls == 0:
            raise ValueError('Precommit a semantic judge allowance for a controlled Evidence outcome')
        self._check_designs(round_plan)
        needed = self._paired_budget(round_plan) + self.plan.interpretation
        needed += _case_budget(self.plan.spec.case_policy.limits)
        if not needed.fits(available(self.root, self.plan)):
            raise CapacityError('The study cannot protect commissioning, both evaluation arms and interpretation')
        put_record(path, commitment)
        return {'round_id': round_plan.round_id, 'digest': digest,
                'protected_evaluation': self._paired_budget(round_plan).model_dump(mode='json')}

    def commission(self, action: Commission) -> dict:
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
        if sum(row['eligible'] and row['cohort'] == cohort.name for row in eligibility) >= cohort.count:
            raise ValueError('The planned cohort allocation is already fulfilled')

        case_plan = self._case_plan(action, round_plan)
        key = self._operation_key(action.round_id, f'case-{action.slot}')
        needed = self._paired_budget(round_plan) + self.plan.interpretation
        needed += self._protected_controls(round_plan, eligibility, cohort.name)
        bound = _case_budget(case_plan.request.limits)
        authority = reserve_capacity(self.root, key, case_plan.digest, bound, protected=needed, kind='case')
        identity = submit_case(self.root, case_plan, request_key=key, authority=authority)
        put_record(path, {'case_id': identity, 'request': action.model_dump(mode='json'), 'operation': key})
        self.pending[identity] = dispatch_case(self.root, identity, self.case_provider, executor=self.executor)
        return {'case_id': identity, 'slot': action.slot, 'state': 'submitted',
                'reserved': bound.model_dump(mode='json')}

    def case_progress(self, action: Slot) -> dict:
        record = self._case(action)
        status = case_status(self.root, record['case_id'])
        if status['state'] == 'terminal':
            return self._retain_completed_case(action, record, case_result(self.root, record['case_id']))
        return {'case_id': record['case_id'], **{key: status[key] for key in ('state', 'attempts')}}

    def await_case(self, action: Slot) -> dict:
        directory, _ = self._round(action)
        record = self._case(action)
        if (directory / 'completed-cases' / f'{action.slot}.json').exists():
            return read_record(directory / 'completed-cases' / f'{action.slot}.json')
        identity = record['case_id']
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
        proof = case_result(self.root, record['case_id'])
        self._retain_completed_case(decision, record, proof)
        _verify_eligibility(decision, proof)
        value = {**decision.model_dump(mode='json'), 'case_id': proof.case_id,
                 'cohort': record['request']['cohort'], 'native_disposition': proof.disposition}
        put_record(directory / 'eligibility' / f'{decision.slot}.json', value)
        return value

    def evaluate(self, action: RoundRef) -> dict:
        directory, plan = self._round(action)
        if (directory / 'result.json').exists():
            return round_summary(read_record(directory / 'result.json'))
        if (directory / 'closed.json').exists():
            raise ValueError('The round already closed without evaluation')
        if active_rsi_jobs(self.directory):
            raise ValueError('Reconcile active RSI admission before starting another evaluation')
        outstanding = _round_active_children(directory)
        if any(child['kind'] == 'case' for child in outstanding):
            raise ValueError('Reconcile outstanding Cases before evaluation')
        snapshot = self._freeze_snapshot(directory, plan)
        baseline = self._run_arm(directory, plan, snapshot, 'baseline')
        if baseline is None:
            return self.run_progress(RunRef(round_id=plan.round_id, arm='baseline'))
        if baseline['graph_state'] != 'complete' or baseline['state'] == 'cancelled':
            raise ValueError('The baseline is incomplete or cancelled; inspect or close this round')
        treatment = self._run_arm(directory, plan, snapshot, 'treatment', parent=baseline['run_id'])
        if treatment is None:
            return self.run_progress(RunRef(round_id=plan.round_id, arm='treatment'))
        result = round_result(self.root, plan, snapshot, baseline['run_id'], treatment['run_id'])
        result['precommitment'] = value_digest(plan.model_dump(mode='json'))
        result['cohorts'] = _cohort_membership(directory)
        result['commissioning'] = _commissioning(directory)
        put_record(directory / 'result.json', result)
        return round_summary(result)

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
        if (directory / 'result.json').exists() or _round_active_children(directory):
            raise ValueError('Retain evaluated results and reconcile any active native work first')
        closure = {'verdict': 'inconclusive', 'reason': action.rationale, 'commissioning': _commissioning(directory)}
        put_record(directory / 'closed.json', closure)
        return closure

    def _run_arm(self, directory: Path, plan: RoundPlan, snapshot: str, label: str,
                 *, parent: str | None = None) -> dict | None:
        result_path = directory / f'{label}-result.json'
        if result_path.exists():
            return read_record(result_path)
        design = plan.baseline if label == 'baseline' else plan.treatment
        case_count = len(inspect_snapshot(self.root, snapshot).roster)
        judgments, donors = _assessment_policy(directory, plan.judge_calls, parent)
        arm_budget = _arm_budget(design, case_count, judgments)
        requires_parent = _design_row(design)['upstream'] is not None
        request = EvaluationRequest(snapshot=snapshot, design=design.id, design_version=design.version,
                                    execution_mode='live', max_usd=arm_budget.usd, task_cap=self.plan.spec.attempts,
                                    seconds=plan.run_seconds, judge_calls=judgments, reuse_from=donors,
                                    upstream_run_id=parent if requires_parent else None)
        native = preflight_evaluation(self.root, request)
        key = self._operation_key(plan.round_id, label)
        bound = Budget(attempts=native.run.max_calls, usd=native.maximum_usd)
        protected = self.plan.interpretation
        if parent is None:
            protected += _arm_budget(plan.treatment, case_count, plan.judge_calls)
        comparison = None
        if parent:
            changes = [ConfigurationChange(path='design', before=f'{plan.baseline.id}@{plan.baseline.version}',
                                           after=f'{plan.treatment.id}@{plan.treatment.version}')]
            if requires_parent:
                changes.append(ConfigurationChange(path='upstream_run', before=None, after=parent))
            old = read_record(directory / 'baseline-run.json')['usd_ceiling']
            operational: list[dict] = []
            if old != str(request.max_usd):
                operational.append({'path': 'max_usd', 'before': old, 'after': str(request.max_usd)})
            if judgments != plan.judge_calls:
                operational.append({'path': 'judge_calls', 'before': plan.judge_calls, 'after': judgments})
            if donors:
                operational.append({'path': 'reuse_from', 'before': [],
                                    'after': [f'{identity}@{native.donor_commitments[identity]}' for identity in donors]})
            comparison = freeze_comparison(self.root, ComparisonPlan.model_validate({
                'incumbent': parent, 'candidate': native, 'intended_treatment': plan.hypothesis.contrast,
                'comparison_kind': _comparison_kind(plan), 'permitted_differences': changes,
                'operational_differences': operational,
            }))
        if not (directory / f'{label}-run.json').exists():
            self._require_time_for_run(plan.run_seconds)
        authority = reserve_capacity(self.root, key, native.digest, bound, protected=protected, kind='evaluation')
        identity = submit_evaluation(self.root, native, request_key=key, comparison=comparison, authority=authority)
        put_record(directory / f'{label}-run.json', {'run_id': identity, 'operation': key,
                   'usd_ceiling': str(request.max_usd), 'plan_digest': native.digest, 'comparison': comparison})
        self.check_dispatch()
        progress = evaluation_status(self.root, identity)
        if progress['state'] == 'pending':
            self._require_time_for_run(plan.run_seconds)
        result = continue_evaluation(self.root, identity, self._invoke_candidate,
                                     judge=self._invoke_judge if self.judge else None, api_key=self.api_key,
                                     max_new_graph_attempts=plan.graph_checkpoint_attempts)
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
        settle_capacity(self.root, record['operation'], Budget(attempts=result.attempts, usd=result.reserved_usd))
        value = {'case_id': result.case_id, 'state': 'terminal', 'disposition': result.disposition,
                 'reason': result.reason, 'criteria': [item.model_dump(mode='json') for item in result.criteria]}
        put_record(directory / 'completed-cases' / f'{action.slot}.json', value)
        return value

    def protected_capacity(self) -> Budget:
        open_rounds = _open_rounds(self.directory)
        if not open_rounds:
            return self._prospective_capacity()
        directory = open_rounds[0]
        plan = read_round_plan(directory)
        selected = directory / 'snapshot.json'
        case_count = len(read_record(selected)['cases']) if selected.exists() else _allocation(plan)
        amount = Budget()
        for label, design in (('baseline', plan.baseline), ('treatment', plan.treatment)):
            key = self._operation_key(plan.round_id, label)
            if not (self.directory / 'capacity' / f'{key}.json').exists():
                amount += _arm_budget(design, case_count, plan.judge_calls)
        if not selected.exists():
            amount += self._next_round_case_capacity(directory, plan)
        return amount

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
            return _case_budget(self.plan.spec.case_policy.limits)
        return Budget()

    def _prospective_capacity(self) -> Budget:
        available_designs = {(row['design']['id'], row['design']['version'])
                             for row in discover_designs() if row['supported_on_v5']}
        workers = sorted((get_agent_design(design.id, version=design.version).workers_per_extraction
                          for design in self.plan.spec.permitted_designs
                          if (design.id, design.version) in available_designs), reverse=True)
        histories = self.plan.spec.desired_cases
        judges = 2 * histories if self.plan.spec.require_preservation else 0
        return _case_budget(self.plan.spec.case_policy.limits) + _evaluation_budget(sum(workers[:2]) * histories, judges)

    def await_active_case(self) -> dict | None:
        for directory in _open_rounds(self.directory):
            slots = _round_pending_cases(directory)
            if slots:
                return self.await_case(Slot(round_id=directory.name, slot=slots[0]))
        return None

    def reconcile_terminal(self) -> None:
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

    def _case_plan(self, action: Commission, plan: RoundPlan):
        hypothesis = CaseHypothesis(question=plan.hypothesis.contrast, capability=plan.hypothesis.mechanism,
                                    expected_observation=plan.hypothesis.prediction,
                                    disconfirming_observation=plan.hypothesis.disconfirmation)
        limits = self.plan.spec.case_policy.limits
        if action.extended_resources:
            if self.plan.spec.extended_case_limits is None:
                raise ValueError('The owner grant has no extended Case envelope')
            limits = self.plan.spec.extended_case_limits
        return preflight_case(self.plan.spec.case_policy.model_copy(update={
            'hypothesis': hypothesis, 'documentary_brief': action.brief, 'objective': action.objective,
            'limits': limits,
        }))

    def _freeze_snapshot(self, directory: Path, plan: RoundPlan) -> str:
        path = directory / 'snapshot.json'
        rows = _records(directory / 'eligibility')
        selected = []
        for cohort in plan.cohorts:
            cases = [row['case_id'] for row in rows if row['eligible'] and row['cohort'] == cohort.name]
            if not cohort.minimum <= len(cases) <= cohort.count:
                raise ValueError(f'Cohort {cohort.name} has not achieved its precommitted allocation')
            selected.extend(cases)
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
        return value_digest([self.plan.digest, round_id, operation])[:32]

    def _check_designs(self, plan: RoundPlan) -> None:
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
        return _arm_budget(plan.baseline, _allocation(plan), plan.judge_calls) + _arm_budget(
            plan.treatment, _allocation(plan), plan.judge_calls)

    def _protected_controls(self, plan: RoundPlan, decisions: list[dict], commissioning: str) -> Budget:
        controls = [group for group in plan.cohorts if group.control]
        if any(group.name == commissioning for group in controls):
            return Budget()
        outstanding = any(sum(row['eligible'] and row['cohort'] == group.name for row in decisions) < group.minimum
                          for group in controls)
        # Work is serial. Protect the next control path and recalculate after its settled Case.
        return _case_budget(self.plan.spec.case_policy.limits) if outstanding else Budget()

    @staticmethod
    def _require_unsealed(directory: Path) -> None:
        if any((directory / name).exists() for name in ('snapshot.json', 'closed.json', 'result.json')):
            raise ValueError('The round is already sealed or closed')


def _case_budget(limits: Limits) -> Budget:
    return Budget(attempts=limits.attempts, usd=limits.max_usd)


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
    stages = [get_agent_design(item.id, version=item.version).stages for item in (plan.baseline, plan.treatment)]
    return 'controlled_intervention' if _design_row(plan.treatment)['upstream'] or stages[0] == stages[1] else 'complete_architectures'


def _verify_eligibility(decision: Eligibility, result: CaseResult) -> None:
    if decision.eligible and (result.admission is None or not decision.evidence):
        raise ValueError('Eligibility requires an independent Case admission and documentary citations')
    sources = {source.id: source.text for source in result.admission.reference.sources} if result.admission else {}
    for citation in decision.evidence:
        if not citation.quote.strip() or citation.quote not in sources.get(citation.source_id, ''):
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


def _active_children(directory: Path) -> list[dict]:
    native = [child for round_dir in _open_rounds(directory) for child in _round_active_children(round_dir)]
    if implementation_active(directory):
        native.append({'kind': 'rsi_implementation', 'id': RSI_IMPLEMENTATION})
    return native + active_rsi_jobs(directory)


def _commissioning(directory: Path) -> dict:
    return {'cases': _records(directory / 'completed-cases'), 'eligibility': _records(directory / 'eligibility')}


def study_status(root: Path) -> dict[str, Any]:
    plan, _ = open_grant(root)
    directory = study_directory(root)
    remaining = available(root, plan)
    terminal = directory / 'terminal.json'
    return {'study': plan.digest, 'terminal': read_record(terminal) if terminal.exists() else None,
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


def cancel_study(root: Path, *, owner: bool = True, settle_implementation: bool = True) -> None:
    directory = study_directory(root)
    if owner:
        put_record(directory / 'cancel.json', {'reason': 'owner_cancelled'})
    if active_rsi_jobs(directory):
        cancel_rsi_jobs(root, directory)
    if settle_implementation and implementation_active(directory):
        plan, _ = open_grant(root)
        reconcile_implementation(root, directory, plan)
    for child in _active_children(directory):
        if child['kind'] == 'rsi_implementation':
            continue
        cancel = cancel_case if child['kind'] == 'case' else cancel_evaluation
        cancel(root, child['id'])


def verify_study(root: Path) -> dict:
    directory = study_directory(root)
    rounds = {}
    for path in sorted((directory / 'rounds').glob('*')):
        if not (path / 'plan.json').exists():
            continue
        plan = read_round_plan(path)
        cases = {item['case_id']: verify_case(root, item['case_id'])
                 for item in _records(path / 'completed-cases')}
        for row in _records(path / 'eligibility'):
            case = cases[row['case_id']]
            decision = {key: row[key] for key in Eligibility.model_fields}
            _verify_eligibility(Eligibility.model_validate(decision), case)
        result_path = path / 'result.json'
        if result_path.exists():
            retained = read_record(result_path)
            snapshot = verify_snapshot(root, retained['snapshot'])
            if {key for key, _ in snapshot.roster} != {row['case_id'] for row in _records(path / 'eligibility') if row['eligible']}:
                raise ValueError('Snapshot membership differs from documented experimental eligibility')
            result = round_result(root, plan, snapshot.digest, retained['baseline'], retained['treatment'])
            result['precommitment'] = value_digest(plan.model_dump(mode='json'))
            result['cohorts'] = _cohort_membership(path)
            result['commissioning'] = _commissioning(path)
            if retained != result:
                raise ValueError('Retained research verdict differs from canonical replay')
            rounds[path.name] = result
        elif (path / 'closed.json').exists():
            rounds[path.name] = read_record(path / 'closed.json')
    status = study_status(root)
    grant, _ = open_grant(root)
    settled = status['terminal'] is not None and status['terminal']['reason'] != 'integrity_stop'
    verify_capacity(root, grant, terminal=settled)
    notes = [read_record(path) for path in sorted((directory / 'turns').glob('*/research-note.json'))]
    result = {'status': status, 'rounds': rounds, 'research_notes': notes}
    if grant.spec.rsi_recorded is not None:
        result['rsi_admissions'] = verify_rsi_jobs(root, directory, grant)
    job = directory / RSI_IMPLEMENTATION
    if (job / 'result.json').exists():
        result['rsi_implementation'] = verify_implementation(root, directory, grant).model_dump(mode='json')
    elif settled and implementation_active(directory):
        raise JournalIntegrityError('Terminal study is missing its RSI implementation outcome')
    return result

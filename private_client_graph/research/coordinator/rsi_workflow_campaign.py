"""LangGraph nodes for unattended, fixed-development experiments."""

from collections.abc import Callable
from functools import partial
from pathlib import Path

from langgraph.graph import END, START, StateGraph

from private_client_graph.research.benchmark_v5.providers import CaseProvider
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record

from .agent import _terminal
from .context import brief
from .contracts import CloseRound, RoundPlan, RoundRef
from .rsi_campaign import (
    CAPACITY_LIMIT, ROUND_LIMIT, campaign_can_start, dispatch_team_turn, evaluated_cycle, failed_cycle,
    implementation_attempt, interpret_round, prepare_coding_recovery, review_attempt, selection_closure,
    settle_incumbent, team_selection,
)
from .rsi_campaign_continuation import select_retained
from .rsi_campaign_evidence import campaign_history
from .rsi_campaign_replay import replay_interpretation, replay_team_progress
from .rsi_campaign_turn import research_turn_path
from .rsi_collaboration import complete_investigation, investigation_key
from .rsi_contracts import ImplementationAdmission
from .rsi_implementation import verify_implementation
from .rsi_rounds import job_key, measurement_runtime
from .rsi_rfi import handler as rfi_handler, protected_rfi_budget, resolve_pending, unresolved_for_round
from .rsi_workflow_state import WorkflowBuilder, WorkflowState
from .study import Study, _verified_rsi_round
from .workflow_recovery import add_nodes, normal_edge


_ROLES = {
    'direction': 'coordinator_direction',
    'analysis': 'research_analyst',
    'design': 'intervention_designer',
    'selection': 'coordinator_selection',
}


def add_campaign(graph: WorkflowBuilder, study: Study, reason: CaseProvider) -> str:
    campaign = _Campaign(study, reason)
    graph.add_node('research_team', _research_team(campaign))
    add_nodes(graph, {
        'next_experiment': campaign.next_experiment,
        'retained_selection': campaign.retained_selection,
        'scientific_feasibility': campaign.commit,
        'candidate_implementation': partial(campaign.implement, recovery=False),
        'implementation_review': partial(campaign.review, recovery=False),
        'coding_recovery': campaign.recover_coding,
        'corrected_implementation': partial(campaign.implement, recovery=True),
        'corrected_review': partial(campaign.review, recovery=True),
        'paired_evaluation': campaign.evaluate,
        'scientific_interpretation': campaign.interpret,
        'incumbent_decision': campaign.settle_incumbent,
        'close_untested': campaign.close_untested,
        'campaign_closure': campaign.close,
        **({
            'measurement_admission': campaign.admit_measurement,
            'measurement_review': campaign.review_measurement,
        } if campaign.live.evaluates_before_review else {}),
    })
    graph.add_conditional_edges('next_experiment', _campaign_route,
                                ['campaign_closure', 'retained_selection', 'research_team', END])
    normal_edge(graph, 'retained_selection', 'scientific_feasibility')
    graph.add_edge('research_team', 'scientific_feasibility')
    resume_after_evaluation = ('measurement_review' if campaign.live.evaluates_before_review
                               else 'scientific_interpretation')
    graph.add_conditional_edges('scientific_feasibility', _campaign_route,
                                ['candidate_implementation', resume_after_evaluation,
                                 'close_untested', 'campaign_closure', END])
    graph.add_conditional_edges('coding_recovery', _campaign_route,
                                ['corrected_implementation', 'close_untested', END])
    if campaign.live.evaluates_before_review:
        normal_edge(graph, 'candidate_implementation', 'measurement_admission')
        normal_edge(graph, 'corrected_implementation', 'measurement_admission')
        graph.add_conditional_edges('measurement_admission', _campaign_route,
                                    ['paired_evaluation', 'coding_recovery', 'close_untested', END])
        normal_edge(graph, 'paired_evaluation', 'measurement_review')
        normal_edge(graph, 'measurement_review', 'scientific_interpretation')
    else:
        normal_edge(graph, 'candidate_implementation', 'implementation_review')
        graph.add_conditional_edges('implementation_review', _campaign_route,
                                    ['paired_evaluation', 'coding_recovery', END])
        normal_edge(graph, 'corrected_implementation', 'corrected_review')
        graph.add_conditional_edges('corrected_review', _campaign_route,
                                    ['paired_evaluation', 'close_untested', END])
        normal_edge(graph, 'paired_evaluation', 'scientific_interpretation')
    normal_edge(graph, 'scientific_interpretation', 'incumbent_decision')
    normal_edge(graph, 'incumbent_decision', 'next_experiment')
    normal_edge(graph, 'close_untested', 'next_experiment')
    normal_edge(graph, 'campaign_closure', END)
    return 'next_experiment'


def reconcile_promotion(study: Study, report: dict) -> None:
    """Complete publication of a promotion that native replay has already verified."""
    campaign = report.get('campaign')
    if not campaign or not report['promotions']:
        return
    promotion = report['promotions'][-1]
    if any(row['round'] == promotion['round_id'] for row in campaign['cycles']):
        return
    cycle = len(campaign['cycles'])
    result = report['rounds'][promotion['round_id']]
    plan = RoundPlan.model_validate(campaign['selections'][cycle]['plan'])
    interpretation = replay_interpretation(study.root, study.plan, study.directory, cycle, plan, result, set())
    if interpretation is None:
        raise JournalIntegrityError('Cannot settle a publication without its sealed interpretation')
    put_record(study.directory / 'campaign' / f'{cycle:03d}' / 'result.json',
               evaluated_cycle(plan, result, interpretation, promotion['to']))


def _campaign_route(state: WorkflowState) -> str:
    return END if state.get('recovery_phase') else state['route']


def _next_role(state: WorkflowState) -> str:
    role = state.get('role')
    return END if state.get('recovery_phase') or role == END else _ROLES.get(state['role'], state['role'])


def _research_team(campaign: '_Campaign'):
    team = StateGraph(WorkflowState)
    nodes: dict[str, Callable[[WorkflowState], WorkflowState]] = {
        node: partial(campaign.role_turn, role) for role, node in _ROLES.items()
    }
    team.add_edge(START, _ROLES['direction'])
    policy = campaign.study.plan.spec.rsi_study
    targets = [*_ROLES.values(), END]
    if policy and policy.collaboration:
        nodes['architecture_investigation'] = campaign.investigate
        targets.append('architecture_investigation')
    add_nodes(team, nodes)
    for node in nodes:
        team.add_conditional_edges(node, _next_role, targets)
    return team.compile(name='RSI research team')


class _Campaign:
    """Resolve the active cycle and its inputs from the existing campaign journal."""

    def __init__(self, study: Study, reason: CaseProvider):
        self.study = study
        self.reason = reason
        self.base = study.directory
        policy = study.plan.spec.rsi_study
        assert policy and policy.live and policy.live.campaign
        self.live = policy.live

    def next_experiment(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        cycle = len(self._completed())
        if cycle == self.live.max_rounds:
            return {'cycle': cycle, 'closure': 'round_limit', 'route': 'campaign_closure'}
        if not campaign_can_start(self.study, cycle):
            return {'cycle': cycle, 'closure': 'capacity_limit', 'route': 'campaign_closure'}
        assert self.live.campaign
        route = 'retained_selection' if self.live.campaign.continuation else 'research_team'
        return {'cycle': cycle, 'mode': 'explore', 'route': route}

    def role_turn(self, role: str, state: WorkflowState) -> WorkflowState:
        cycle = state['cycle']
        path = self._cycle(state)
        if (path / 'selection.json').exists():
            return {'role': END}
        if not campaign_can_start(self.study, cycle):
            return {'closure': 'capacity_limit', 'role': END}
        history = campaign_history(self.base, self.study.plan, self._completed()[:cycle])
        application = brief(self.study)
        team, previous, slot = replay_team_progress(self.study.root, self.study.plan, self.base, cycle, history, set())
        if self._pending_inquiry(cycle, slot, previous):
            return {'role': 'architecture_investigation', 'turn': slot, 'mode': 'explore'}
        if team.can_dispatch and not team.completed and team.phase == role:
            self.study.check_dispatch()
            previous = dispatch_team_turn(self.study, self.reason, cycle, slot, team, history, application, previous)
            slot += 1
        if self._pending_inquiry(cycle, slot, previous):
            return {'role': 'architecture_investigation', 'turn': slot, 'mode': 'explore'}
        if team.can_dispatch and not team.completed:
            return {'role': team.phase, 'turn': slot, 'mode': team.mode}
        put_record(path / 'selection.json', team_selection(team, previous, slot))
        return {'role': END, 'turn': slot, 'mode': 'verify'}

    def _pending_inquiry(self, cycle: int, slot: int, previous: dict) -> bool:
        if previous.get('tool') != 'investigate_intervention' or previous['status'] != 'accepted':
            return False
        key = investigation_key(research_turn_path(self.base, cycle, slot - 1))
        return not (self.base / key / 'result.json').exists()

    def investigate(self, state: WorkflowState) -> WorkflowState:
        cycle = state['cycle']
        history = campaign_history(self.base, self.study.plan, self._completed()[:cycle])
        team, previous, slot = replay_team_progress(self.study.root, self.study.plan, self.base, cycle, history, set())
        if self._pending_inquiry(cycle, slot, previous):
            complete_investigation(self.study, cycle, slot - 1, team, previous['result'])
        return {'role': 'selection', 'turn': slot, 'mode': 'decide'}

    def retained_selection(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        if not campaign_can_start(self.study, state['cycle']):
            return {'closure': 'capacity_limit'}
        select_retained(self.study, self.reason, self._cycle(state))
        return {'mode': 'verify'}

    def commit(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        if state.get('closure') == 'capacity_limit':
            return {'route': 'campaign_closure'}
        selection = read_record(self._cycle(state) / 'selection.json')
        if selection['state'] != 'selected':
            return {'closure': 'selection', 'route': 'campaign_closure', 'mode': 'close'}
        # Validate the sealed roster, lineage and thresholds against the canonical comparator.
        plan = RoundPlan.model_validate(selection['plan'])
        self.study.commit_round(plan)
        directory = self.base / 'rounds' / plan.round_id
        if (directory / 'result.json').exists():
            route = 'measurement_review' if self.live.evaluates_before_review else 'scientific_interpretation'
        elif (directory / 'closed.json').exists():
            route = 'close_untested'
        else:
            route = 'candidate_implementation'
        return {'mode': 'verify', 'route': route}

    def implement(self, state: WorkflowState, *, recovery: bool) -> WorkflowState:
        self.study.check_dispatch()
        plan, _ = self._round(state)
        key = job_key(plan.round_id, recovery=recovery)
        if not (self.base / key / 'result.json').exists():
            campaign = self.live.campaign
            assert campaign
            if campaign.research_feedback:
                cycle = state['cycle']
                implementation_attempt(self.study, plan, recovery=recovery,
                    research_feedback=rfi_handler(self.study, self.reason, cycle, plan, recovery=recovery),
                    feedback_budget=protected_rfi_budget(self.study.plan, self.base, cycle))
            else:
                implementation_attempt(self.study, plan, recovery=recovery)
        return ({'mode': 'verify', 'corrected_measurement': recovery} if self.live.evaluates_before_review
                else {'mode': 'verify'})

    def admit_measurement(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, directory = self._round(state)
        campaign = self.live.campaign
        assert campaign and self.study.plan.spec.rsi_study
        recovery = state.get('corrected_measurement', False)
        if campaign.research_feedback:
            resolve_pending(self.study, self.reason, state['cycle'], plan)
        result = self._implementation(plan, recovery)
        implementation = result['implementation']
        if not implementation or implementation['disposition'] != 'passed' or not implementation['trusted_tests']:
            return {'route': 'close_untested' if recovery else 'coding_recovery'}
        seal = ImplementationAdmission.model_validate(implementation)
        if recovery:
            previous = self._implementation(plan, False)['implementation']
            if previous and previous['tree'] == seal.tree:
                return {'route': 'close_untested'}
        receipt = {'cycle': state['cycle'], 'job': job_key(plan.round_id, recovery=recovery),
                   'admission': seal.commitment}
        put_record(directory / 'campaign-measurement.json', receipt)
        measurement_runtime(self.base, plan.round_id, self.study.plan.spec.rsi_study, seal)
        return {'route': 'paired_evaluation', 'mode': 'verify'}

    def review_measurement(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, directory = self._round(state)
        if not (directory / 'result.json').is_file():
            raise JournalIntegrityError('Independent fidelity review requires the sealed measurement')
        receipt = read_record(directory / 'campaign-measurement.json')
        recovery = receipt['job'] == job_key(plan.round_id, recovery=True)
        _, review = review_attempt(self.study, self.reason, state['cycle'], plan, self._implementation(plan, recovery),
                                   recovery=recovery)
        if review is None:
            raise JournalIntegrityError('The sealed measurement is missing its matching reviewable implementation')
        return {'mode': 'verify'}

    def review(self, state: WorkflowState, *, recovery: bool) -> WorkflowState:
        self.study.check_dispatch()
        plan, _ = self._round(state)
        campaign = self.live.campaign
        assert campaign
        if campaign.research_feedback:
            resolve_pending(self.study, self.reason, state['cycle'], plan)
        result = self._implementation(plan, recovery)
        admitted, _ = review_attempt(self.study, self.reason, state['cycle'], plan, result, recovery=recovery)
        failure = 'close_untested' if recovery else 'coding_recovery'
        return {'mode': 'verify', 'route': 'paired_evaluation' if admitted else failure}

    def recover_coding(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, directory = self._round(state)
        path = directory / 'initial-review.json'
        review = read_record(path) if path.exists() else None
        accepted = prepare_coding_recovery(self.study, plan, self._implementation(plan, False), review)
        return {'mode': 'recover', 'route': 'corrected_implementation' if accepted else 'close_untested'}

    def evaluate(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, _ = self._round(state)
        self.study.evaluate(RoundRef(round_id=plan.round_id))
        return {'mode': 'decide'}

    def interpret(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, directory = self._round(state)
        interpret_round(self.study, self.reason, state['cycle'], plan, self._comparison(plan, directory))
        return {'mode': 'decide'}

    def settle_incumbent(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, directory = self._round(state)
        comparison = self._comparison(plan, directory)
        interpretation = replay_interpretation(self.study.root, self.study.plan, self.base, state['cycle'],
                                               plan, comparison, set())
        if interpretation is None:
            raise JournalIntegrityError('Incumbent decision has no settled interpretation')
        outcome = settle_incumbent(self.study, plan, comparison, interpretation, self._prior_incumbent(state))
        put_record(self._cycle(state) / 'result.json', outcome)
        return {'mode': 'verify'}

    def close_untested(self, state: WorkflowState) -> WorkflowState:
        self.study.check_dispatch()
        plan, directory = self._round(state)
        if not (directory / 'closed.json').exists():
            rationale = ('The intervention remains untested after a retained implementation RFI.'
                         if unresolved_for_round(self.base, plan.round_id) else
                         'Implementation or independent review did not pass within the authorized recovery allowance.')
            self.study.close_round(CloseRound(round_id=plan.round_id, rationale=rationale))
        put_record(self._cycle(state) / 'result.json', failed_cycle(plan.round_id, self._prior_incumbent(state), self.base))
        return {'mode': 'close'}

    def close(self, state: WorkflowState) -> WorkflowState:
        closure = state['closure']
        if closure == 'selection':
            reason, message = selection_closure(read_record(self._cycle(state) / 'selection.json'))
        elif closure == 'round_limit' and len(self._completed()) == self.live.max_rounds:
            reason, message = 'limits_reached', ROUND_LIMIT
        elif closure == 'capacity_limit' and not campaign_can_start(self.study, state['cycle']):
            reason, message = 'limits_reached', CAPACITY_LIMIT
        else:
            raise JournalIntegrityError('Workflow closure differs from the native campaign records')
        _terminal(self.study, reason, message)
        return {'mode': 'close'}

    def _comparison(self, plan: RoundPlan, directory: Path) -> dict:
        if self.live.evaluates_before_review:
            return _verified_rsi_round(self.study.root, directory, self.study.plan, plan)
        return read_record(directory / 'result.json')

    def _round(self, state: WorkflowState) -> tuple[RoundPlan, Path]:
        selection = read_record(self._cycle(state) / 'selection.json')
        plan = RoundPlan.model_validate(selection['plan'])
        directory = self.base / 'rounds' / plan.round_id
        if read_record(directory / 'plan.json')['plan'] != selection['plan']:
            raise JournalIntegrityError('Workflow round differs from the committed selection')
        return plan, directory

    def _implementation(self, plan: RoundPlan, recovery: bool) -> dict:
        return verify_implementation(self.study.root, self.base, self.study.plan,
                                     key=job_key(plan.round_id, recovery=recovery)).model_dump(mode='json')

    def _cycle(self, state: WorkflowState) -> Path:
        cycle = state['cycle']
        completed = len(self._completed())
        if not 0 <= cycle < self.live.max_rounds or cycle not in (completed, completed - 1):
            raise JournalIntegrityError('Workflow cycle differs from the retained campaign order')
        return self.base / 'campaign' / f'{cycle:03d}'

    def _completed(self) -> list[dict]:
        from .rsi_open_cycle import inherited

        carried = inherited(self.base, self.study.plan)
        completed = list(carried['campaign']['cycles']) if carried else []
        for cycle, path in enumerate(sorted((self.base / 'campaign').glob('*/result.json')), start=len(completed)):
            if path.parent.name != f'{cycle:03d}' or cycle >= self.live.max_rounds:
                raise JournalIntegrityError('Workflow found an invalid campaign result order')
            completed.append(read_record(path))
        return completed

    def _prior_incumbent(self, state: WorkflowState) -> str:
        completed = self._completed()[:state['cycle']]
        policy = self.study.plan.spec.rsi_study
        assert policy
        return completed[-1]['incumbent'] if completed else policy.baseline

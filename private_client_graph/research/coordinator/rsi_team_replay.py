"""Replay specialized RSI handoffs against the native reasoning receipts."""

from pathlib import Path

from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest

from .authority import StudyPlan
from .deepseek_reasoning import sealed_reason_completion, verify_reason_request, with_previous_tool
from .rsi_continuation import SelectRetainedIntervention
from .rsi_team import TeamState, _decode_team, _native_proposal, _selected, _team_packet, _team_result
from .rsi_team_contracts import CoordinatorDecision
from .tool_feedback import ToolValidationError


def verify_team(root: Path, directory: Path, plan: StudyPlan, history: dict) -> dict | None:
    """Replay accepted handoffs from the frozen packets and sealed provider completions."""
    live = plan.spec.rsi_study
    assert live and live.live and live.live.decision_continuation and live.live.decision_continuation.team
    team = TeamState.from_history(live.live.decision_continuation.team, history)
    previous: dict = {}
    application = read_record(directory / 'brief.json') if (directory / 'brief.json').exists() else {}
    decision = None
    for path in sorted((directory / 'turns').glob('*/outcome.json')):
        outcome = read_record(path)
        if outcome.get('status') == 'team_exhausted':
            _verify_exhaustion(path, team, outcome)
            previous = outcome
            break
        packet = Packet.model_validate(read_record(path.with_name('request.json')))
        verify_reason_request(path.parent, packet)
        expected = _team_packet(plan, team, history, application, previous)
        if (value_digest(packet.payload) != value_digest(expected.payload) or packet.tools != expected.tools
                or packet.prompt != expected.prompt or packet.route != expected.route or packet.stage != expected.stage):
            raise JournalIntegrityError('Retained role packet differs from the canonical handoff or menu')
        if previous.get('team_phase') == team.phase:
            expected = with_previous_tool(expected, path.parent, previous, rejection_root=root,
                                          include_rejected_handoff=team.correcting)
        if packet.native_history != expected.native_history:
            raise JournalIntegrityError('Retained private reasoning history differs from the authorized role transcript')
        if outcome['status'] == 'accepted':
            response = ProviderResponse.model_validate(read_record(path.with_name('response.json')))
            sealed_reason_completion(root, path.parent, response)
            name, action = _decode_team(packet, response)
            expected_result = _team_result(plan, team, history, application, name, action)
            if name != outcome.get('tool') or action.model_dump(mode='json') != outcome['arguments']:
                raise JournalIntegrityError('Accepted role handoff differs from its native tool response')
            if isinstance(action, CoordinatorDecision) and action.proposal_id:
                decision = _verify_selection(root, directory, path, history, plan, team, action, expected_result)
                expected_result = decision
            if value_digest(expected_result) != value_digest(outcome['result']):
                raise JournalIntegrityError('Accepted role result differs from its replayed evidence or decision')
        elif team.proposal_recovery and outcome['status'] == 'rejected':
            _verify_proposal_rejection(root, path, plan, team, history, application, packet, outcome)
        team.consume(outcome)
        previous = outcome
    _verify_team_terminal(directory, previous, decision)
    return decision


def _verify_proposal_rejection(root: Path, path: Path, plan: StudyPlan, team: TeamState, history: dict,
                               application: dict, packet: Packet, outcome: dict) -> None:
    response = ProviderResponse.model_validate(read_record(path.with_name('response.json')))
    sealed_reason_completion(root, path.parent, response)
    name = None
    try:
        name, action = _decode_team(packet, response)
        _team_result(plan, team, history, application, name, action)
    except ToolValidationError as error:
        _same_rejection(outcome, team, error)
    except ValueError as error:
        if isinstance(error, JournalIntegrityError) or name is None:
            raise
        _same_rejection(outcome, team, ToolValidationError(
            name, field='arguments', code='invalid_team_handoff', message=str(error)[:400]))
    else:
        codes = {issue['code'] for issue in outcome.get('validation_feedback', {}).get('issues', ())}
        if codes & {'unreachable_delta', 'unresolved_comparator', 'comparator_uncertainty',
                    'wrong_proposal', 'changed_comparator_scope', 'unjustified_mechanism_change'}:
            raise JournalIntegrityError('A feasible proposal was recorded as failing the comparator or scope check')


def _same_rejection(outcome: dict, team: TeamState, error: ToolValidationError) -> None:
    if outcome != {**error.rejection(), 'team_phase': team.phase}:
        raise JournalIntegrityError('Retained proposal validation feedback differs from native replay') from error


def _verify_exhaustion(path: Path, team: TeamState, outcome: dict) -> None:
    if outcome['team_phase'] != team.phase or team.can_dispatch:
        raise JournalIntegrityError('Research phase stopped before exhausting its protected allowance')
    turn = path.parent
    if (any(item != path for item in turn.iterdir())
            or any(item.name > turn.name for item in turn.parent.iterdir())):
        raise JournalIntegrityError('Unexpected request or trailing turns after the exhausted research phase')


def _verify_selection(root: Path, directory: Path, path: Path, history: dict, plan: StudyPlan, team: TeamState,
                      action: CoordinatorDecision, explanation: dict) -> dict:
    from .rsi_rounds import round_lineage

    assert action.proposal_id is not None
    chosen = _selected(team, action.proposal_id)
    proposal = _native_proposal(chosen, action)
    if isinstance(proposal, SelectRetainedIntervention):
        expected = {'kind': 'retain_untested_intervention', 'round_id': proposal.round_id,
                    'precommitment': chosen['precommitment'], 'rationale': proposal.rationale}
    else:
        canonical = proposal.model_dump(mode='json')
        lineage = round_lineage(root, directory, plan, proposal)
        expected = {'kind': 'new_intervention_proposal', 'round_id': proposal.round_id,
                    'proposal': {'plan': canonical, 'digest': value_digest(canonical), 'lineage': value_digest(lineage)}}
    decision = read_record(directory / 'recursive-decision.json')
    live = plan.spec.rsi_study
    assert live and live.live and live.live.decision_continuation
    inherited = [row['turn'] for row in history['checkpoint_reads']
                 if row['arguments']['section'] == 'case'
                 or row['arguments'] == {'section': 'round', 'reference': history['completed_round']}]
    if decision != {'research_decision': True, 'proposal': expected, 'completed_round': history['completed_round'],
                    'history_sha256': live.live.decision_continuation.history_sha256,
                    'supporting_comparison_turns': [], 'decision_turn': int(path.parent.name),
                    'inherited_comparison_turns': inherited, 'team_decision': explanation}:
        raise JournalIntegrityError('Coordinator selection differs from its sealed advisory proposal')
    return decision


def _verify_team_terminal(directory: Path, previous: dict, decision: dict | None) -> None:
    terminal_path = directory / 'terminal.json'
    if not terminal_path.exists():
        return
    terminal = read_record(terminal_path)
    if (terminal['reason'] == 'decision_recorded') != (decision is not None):
        raise JournalIntegrityError('Team checkpoint terminal differs from its sealed Coordinator selection')
    result = previous.get('result', {})
    declined = previous.get('tool') == 'decide_research' and bool(result.get('team_decline'))
    if ((terminal['reason'] == 'no_useful_action') != declined
            or (declined and result['interpretation'] != terminal['interpretation'])):
        raise JournalIntegrityError('Team checkpoint voluntary closure differs from the Coordinator decision')
    if terminal['reason'] == 'progress_limit' and previous.get('status') != 'team_exhausted':
        raise JournalIntegrityError('Team checkpoint progress limit has no exhausted phase')


def exhausted_analyst_handoff(source: Path) -> Path:
    """Identify the original settled Analyst failure without reopening the donor."""
    from .authority import open_grant, study_ledger, verify_capacity

    owner, _ = open_grant(source)
    policy = owner.spec.rsi_study
    decision = policy.live.decision_continuation if policy and policy.live else None
    directory = study_ledger(source) / 'coordinator'
    if directory.resolve() != directory or not directory.is_relative_to(source):
        raise JournalIntegrityError('Original team handoff is outside owner custody')
    terminal = read_record(directory / 'terminal.json')
    turns = sorted((directory / 'turns').glob('*/outcome.json'))
    if (not decision or not decision.team or decision.team.recovery or len(turns) < 2
            or terminal != {'reason': 'progress_limit', 'rounds': [], 'partial_rounds': [],
                            'interpretation': 'The analysis phase exhausted its protected allowance without a valid handoff.'}
            or read_record(turns[-1]) != {'status': 'team_exhausted', 'team_phase': 'analysis'}
            or (directory / 'cancel.json').exists() or (directory / 'recursive-decision.json').exists()
            or any((directory / 'rounds').glob('*/plan.json')) or any((directory / 'promotions').glob('*.json'))):
        raise JournalIntegrityError('Handoff recovery needs the closed original Analyst validation failure')
    last = turns[-2]
    rejected = read_record(last)
    if (rejected.get('status') != 'rejected' or rejected.get('team_phase') != 'analysis'
            or rejected.get('validation_feedback', {}).get('tool') != 'submit_analysis'):
        raise JournalIntegrityError('The final Analyst attempt did not contain a correctable synthesis rejection')
    verify_capacity(source, owner, terminal=True)
    return last


def resumed_team_history(source: Path) -> dict:
    """Adopt verified direction and evidence and the exact rejected draft as correction input."""
    from .authority import open_grant, study_ledger
    from .rsi_continuation import decision_history

    last = exhausted_analyst_handoff(source)
    owner, _ = open_grant(source)
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.baseline_recovery and policy.live.decision_continuation
    history = decision_history(policy.live.baseline_recovery.source_root, policy.live.decision_continuation)
    directory = study_ledger(source) / 'coordinator'
    if verify_team(source, directory, owner, history) is not None:
        raise JournalIntegrityError('A recorded research decision cannot be reopened as a handoff failure')
    request = Packet.model_validate(read_record(last.with_name('request.json')))
    response = ProviderResponse.model_validate(read_record(last.with_name('response.json')))
    verify_reason_request(last.parent, request)
    _, receipt = sealed_reason_completion(source, last.parent, response)
    rejected = read_record(last)
    try:
        _decode_team(request, response)
    except ToolValidationError as error:
        if rejected != {**error.rejection(), 'team_phase': 'analysis'}:
            raise JournalIntegrityError('Rejected Analyst feedback differs from native validation') from error
    else:
        raise JournalIntegrityError('The supposedly rejected Analyst synthesis now validates')
    assert response.tool_calls is not None
    arguments = response.tool_calls[0]['function']['arguments']
    if len(arguments.encode()) > 24576:
        raise JournalIntegrityError('The rejected synthesis does not fit the bounded correction context')
    outcomes = [read_record(path) for path in sorted((directory / 'turns').glob('*/outcome.json'))]
    accepted = {row['tool']: row['result'] for row in outcomes if row['status'] == 'accepted'
                and row['tool'] == 'delegate_research'}
    if 'delegate_research' not in accepted or any(row.get('tool') == 'submit_analysis' for row in outcomes):
        raise JournalIntegrityError('Handoff recovery requires a verified direction without an accepted synthesis')
    evidence = {row['result']['evidence']: row['result'] for row in outcomes
                if row['status'] == 'accepted' and row['tool'] == 'read_team_evidence'}
    history['team_handoff_recovery'] = {'direction': accepted['delegate_research'], 'evidence': evidence,
        'rejected_synthesis': {'tool_arguments_json': arguments, 'validation_feedback': rejected['validation_feedback'],
                              'source_completion_sha256': receipt, 'disposition': 'rejected'}}
    return history


def resumed_proposal_history(source: Path) -> dict:
    """Carry a sealed selection into correction without reopening its advisory decision."""
    from typing import get_args

    from .authority import open_grant, study_ledger, verify_capacity
    from .contracts import Metric, RoundPlan
    from .rsi_continuation import decision_history
    from .rsi_feasibility import comparator_diagnostic, require_feasible_thresholds
    from .rsi_live_fixed import verified_comparator
    from .rsi_rounds import admitted_runtime, round_lineage

    owner, _ = open_grant(source)
    policy = owner.spec.rsi_study
    live = policy.live if policy else None
    prior = live.decision_continuation if live else None
    if not policy or not live or not live.baseline_recovery or not prior or not prior.team:
        raise JournalIntegrityError('Proposal correction requires a completed specialized team checkpoint')
    assert policy.fixed_snapshot is not None
    directory = study_ledger(source) / 'coordinator'
    if (directory.resolve() != directory or not directory.is_relative_to(source)
            or (directory / 'cancel.json').exists()
            or any((directory / 'rounds').glob('*/plan.json')) or any((directory / 'promotions').glob('*.json'))):
        raise JournalIntegrityError('Proposal correction requires an advisory-only donor in trusted custody')
    terminal = read_record(directory / 'terminal.json')
    if terminal['reason'] != 'decision_recorded' or terminal['rounds'] or terminal['partial_rounds']:
        raise JournalIntegrityError('Proposal correction requires a closed advisory selection with zero scientific rounds')
    verify_capacity(source, owner, terminal=True)
    history = decision_history(live.baseline_recovery.source_root, prior)
    selection = verify_team(source, directory, owner, history)
    if not selection or selection['proposal']['kind'] != 'new_intervention_proposal':
        raise JournalIntegrityError('Only a previously selected new proposal can enter threshold correction')
    team = TeamState.from_history(prior.team, history)
    for path in sorted((directory / 'turns').glob('*/outcome.json')):
        team.consume(read_record(path))
    if team.design is None or team.analysis is None or team.direction is None:
        raise JournalIntegrityError('Proposal correction requires verified Designer and Analyst handoffs')

    plan = RoundPlan.model_validate(selection['proposal']['proposal']['plan'])
    comparator = round_lineage(source, directory, owner, plan)['comparator']
    runtime = admitted_runtime(source, directory, owner, comparator)
    report = verified_comparator(source, policy.fixed_snapshot, runtime)
    try:
        require_feasible_thresholds(plan.outcome, plan.guardrails, report, comparator)
    except ToolValidationError as error:
        error.tool = 'submit_proposals'
        feedback = error.rejection()['validation_feedback']
    else:
        raise JournalIntegrityError('The selected proposal is already feasible and needs no threshold correction')

    metrics = get_args(Metric)
    history['team_proposal_recovery'] = {
        'direction': team.direction, 'analysis': team.analysis, 'evidence': team.evidence,
        'original_design': team.design, 'original_selection': selection, 'comparator': comparator,
        'comparator_report': {**{key: report[key] for key in ('run_id', 'state', 'graph_state', *metrics)},
                              'assessment': {'score_bounds': report['assessment'].get('score_bounds', {})}},
        'comparator_metrics': [comparator_diagnostic(report, comparator, metric, direction)
                               for metric in metrics for direction in ('increase', 'decrease')],
        'validation_feedback': feedback,
    }
    return history

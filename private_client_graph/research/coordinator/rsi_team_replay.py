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


def verify_team(root: Path, directory: Path, plan: StudyPlan, history: dict) -> dict | None:
    """Replay accepted handoffs from the frozen packets and sealed provider completions."""
    live = plan.spec.rsi_study
    assert live and live.live and live.live.decision_continuation and live.live.decision_continuation.team
    team = TeamState(live.live.decision_continuation.team)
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
            expected = with_previous_tool(expected, path.parent, previous, rejection_root=root)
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
        team.consume(outcome)
        previous = outcome
    _verify_team_terminal(directory, previous, decision)
    return decision


def _verify_exhaustion(path: Path, team: TeamState, outcome: dict) -> None:
    if outcome['team_phase'] != team.phase or team.remaining(team.phase):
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

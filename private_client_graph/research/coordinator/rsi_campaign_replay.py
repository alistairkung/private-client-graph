"""Replay campaign phase transitions over sealed native decisions and Evaluations."""

from pathlib import Path

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.retained_inputs import value_digest

from .authority import StudyPlan, study_ledger
from .contracts import RoundPlan
from .deepseek_reasoning import with_previous_tool
from .rsi_campaign import (
    evaluated_cycle, failed_cycle, interpretation_decoder, interpretation_packet, missing_interpretation,
    recovery_feedback, team_decoder, team_packet, team_selection,
)
from .rsi_campaign_evidence import campaign_history
from .rsi_campaign_review import replay_review
from .rsi_campaign_turn import replay_turn, research_turn_path, turn_path
from .rsi_collaboration import investigation_key, retained_investigation
from .rsi_contracts import ImplementationAdmission
from .rsi_rounds import job_key
from .rsi_rfi import replay_rfis
from .rsi_team import TeamState


def verify_campaign(root: Path, owner: StudyPlan, rounds: dict, promotions: list[dict]) -> dict:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    base = study_ledger(root) / 'coordinator'
    terminal_path = base / 'terminal.json'
    terminal = read_record(terminal_path) if terminal_path.exists() else None
    from .rsi_open_cycle import inherited

    carried = inherited(base, owner)
    prefix = carried['campaign'] if carried else None
    completed: list[dict] = list(prefix['cycles']) if prefix else []
    selections = list(prefix['selections']) if prefix else []
    start = len(completed)
    used_turns: set[Path] = set()
    round_ids = set()
    result = None
    promoted = {event['round_id']: event for event in promotions}
    candidates = sorted((base / 'campaign').glob('*'))
    if (any(path.name != f'{i:03d}' for i, path in enumerate(candidates, start=start))
            or start + len(candidates) > policy.live.max_rounds):
        raise JournalIntegrityError('Campaign cycle inventory exceeds or skips the authorized ordering')
    baseline_ready = carried is not None or (base / 'fixed-baseline' / 'baseline-result.json').exists()
    if not baseline_ready:
        if candidates or rounds or promotions or any((base / 'turns').glob('*/request.json')):
            raise JournalIntegrityError('Campaign research preceded independent baseline Evaluation')
        return {'cycles': [], 'selections': [], 'incumbent': policy.baseline, 'scope': 'fixed_development'}
    for cycle in range(start, policy.live.max_rounds):
        path = base / 'campaign' / f'{cycle:03d}'
        if not path.exists() and not turn_path(base, cycle, 0).exists():
            break
        history = campaign_history(base, owner, completed)
        if policy.live.campaign.continuation:
            from .rsi_campaign_continuation import replay_retained

            selection = replay_retained(root, owner, used_turns)
        else:
            selection = _selection(root, owner, base, cycle, history, used_turns)
        if (path / 'selection.json').exists():
            if selection != read_record(path / 'selection.json'):
                raise JournalIntegrityError('Campaign selection differs from its replayed role decisions')
            selections.append(selection)
        else:
            # Atomic publication can leave the final directory after the roles finish.
            # A committed round or another cycle still requires a published selection.
            if path.exists() and (selection is None or (path / 'result.json').exists() or cycle + 1 < start + len(candidates)):
                raise JournalIntegrityError('Campaign cycle is missing its selection')
            break
        if selection is None or selection['state'] != 'selected':
            break
        plan = RoundPlan.model_validate(selection['plan'])
        round_ids.add(plan.round_id)
        round_dir = base / 'rounds' / plan.round_id
        if (round_dir / 'plan.json').exists() and read_record(round_dir / 'plan.json')['plan'] != selection['plan']:
            raise JournalIntegrityError('Campaign commitment differs from the selected proposal')
        replay_rfis(root, owner, base, cycle, plan, used_turns)
        _reviews(root, owner, base, cycle, plan, used_turns)
        result = rounds.get(plan.round_id)
        if not (path / 'result.json').exists():
            if result and 'comparison' in result:
                replay_interpretation(root, owner, base, cycle, plan, result, used_turns)
            break
        if not result:
            raise JournalIntegrityError('Campaign marked an unsettled experiment complete')
        incumbent = history['incumbent']
        if 'comparison' in result:
            if result.get('measurement_classification') == 'awaiting_fidelity_review':
                raise JournalIntegrityError('Campaign closed a measured round without independent review')
            interpretation = replay_interpretation(root, owner, base, cycle, plan, result, used_turns)
            if interpretation is None:
                raise JournalIntegrityError('Campaign closed without its protected interpretation attempts')
            promotion = promoted.pop(plan.round_id, None)
            if interpretation.get('decision') == 'promote':
                if not promotion or promotion['rationale'] != interpretation['rationale']:
                    raise JournalIntegrityError('Campaign promotion differs from the Coordinator decision')
                incumbent = result['candidate']
            elif promotion:
                raise JournalIntegrityError('Campaign promoted without Coordinator approval')
            expected = evaluated_cycle(plan, result, interpretation, incumbent)
        else:
            if result.get('hypothesis_disposition') != 'untested':
                raise JournalIntegrityError('An operational failure cannot settle a scientific hypothesis')
            expected = failed_cycle(plan.round_id, incumbent, base)
            closure = round_dir / 'closed.json'
            if closure.exists() and read_record(closure).get('implementation_status') != expected['state']:
                raise JournalIntegrityError('Campaign closure differs from its operational or RFI disposition')
        if expected != read_record(path / 'result.json'):
            raise JournalIntegrityError('Campaign cycle differs from canonical experimental replay')
        completed.append(expected)
    retained_turns = {path.parent for path in (base / 'turns').glob('*/outcome.json')}
    inquiry_jobs = {path.parent.name for path in base.glob('rsi-investigation-*/grant.json')}
    if not inquiry_jobs <= {investigation_key(turn) for turn in used_turns
                            if read_record(turn / 'outcome.json').get('tool') == 'investigate_intervention'}:
        raise JournalIntegrityError('Campaign contains an architecture inquiry outside its verified research turns')
    retained_rounds = {path.parent.name for path in (base / 'rounds').glob('*/plan.json')}
    if retained_turns != used_turns or not retained_rounds <= round_ids:
        raise JournalIntegrityError('Campaign contains unbound role turns or scientific rounds')
    if promoted:
        # A crash may leave a promotion before its cycle summary. It must still match the sealed decision.
        if terminal or not result or len(promoted) != 1 or plan.round_id not in promoted:
            raise JournalIntegrityError('Campaign contains an unbound provisional promotion')
        interpretation = replay_interpretation(root, owner, base, cycle, plan, result, used_turns)
        if (interpretation is None or interpretation.get('decision') != 'promote'
                or interpretation['rationale'] != promoted[plan.round_id]['rationale']):
            raise JournalIntegrityError('Campaign contains an unbound provisional promotion')
    if terminal and terminal['reason'] in ('no_useful_action', 'progress_limit'):
        state = 'declined' if terminal['reason'] == 'no_useful_action' else 'exhausted'
        if not selections or selections[-1]['state'] != state or selections[-1]['interpretation'] != terminal['interpretation']:
            raise JournalIntegrityError('Campaign closure differs from its research decision or recorded progress limit')
    return {'cycles': completed, 'selections': selections, 'scope': 'fixed_development',
            'incumbent': promotions[-1]['to'] if promotions else prefix['incumbent'] if prefix else policy.baseline}


def _selection(root, owner, base, cycle, history, used_turns):
    team, previous, index = replay_team_progress(root, owner, base, cycle, history, used_turns)
    if team.can_dispatch and not team.completed:
        return None
    return team_selection(team, previous, index)


def replay_team_progress(root: Path, owner: StudyPlan, base: Path, cycle: int, history: dict,
                         used_turns: set[Path]) -> tuple[TeamState, dict, int]:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    from .context import retained_brief

    application = retained_brief(base / 'brief.json', policy)
    from .rsi_open_cycle import continuation, inherited

    team = TeamState(policy.live.campaign.team, transport_recovery=True,
                     investigation_limit=policy.collaboration.investigations_per_round if policy.collaboration else 0)
    profile = continuation(owner)
    carried = inherited(base, owner)
    if profile and carried and cycle == carried['cycle']:
        team.phase = 'analysis'
        team.handoff_only = profile.handoff_only
        team.direction = carried['direction']
        team.evidence = dict(carried['observations'])
        team.allowance = team.allowance.model_copy(update={
            'analysis': profile.analyst_turns, 'recovery': carried['analyst_recovery_remaining'] or None,
        })
    previous: dict = {}
    index = 0
    while team.can_dispatch and not team.completed:
        turn = research_turn_path(base, cycle, index)
        if not (turn / 'outcome.json').exists():
            break
        packet = team_packet(owner, team, history, application, previous, turn, root)
        previous = replay_turn(root, turn, packet, team_decoder(root, owner, team, history, application))
        used_turns.add(turn)
        previous = {**previous, 'team_phase': team.phase}
        team.consume(previous)
        if previous.get('tool') == 'investigate_intervention' and previous['status'] == 'accepted':
            inquiry = previous['result']
            report = retained_investigation(root, base, owner, turn, inquiry)
            if report is not None:
                team.architecture.setdefault(inquiry['proposal_digest'], []).append(report)
            elif (research_turn_path(base, cycle, index + 1) / 'request.json').exists():
                raise JournalIntegrityError('Research continued without settling its architecture investigation')
        index += 1
    return team, previous, index


def _reviews(root, owner, base, cycle, plan, used_turns):
    directory = base / 'rounds' / plan.round_id
    initial_review = None
    original = None
    for recovery in (False, True):
        path = base / job_key(plan.round_id, recovery=recovery) / 'result.json'
        if not path.exists():
            continue
        result = read_record(path)
        policy = owner.spec.rsi_study
        assert policy and policy.live
        measurement = directory / 'campaign-measurement.json'
        recorded = read_record(measurement) if measurement.exists() else None
        if recovery:
            if original is None:
                raise JournalIntegrityError('Campaign correction is missing the original coding result')
            feedback = recovery_feedback(root, base, plan.round_id, original, initial_review)
            if feedback is None or read_record(directory / 'coding-recovery.json') != {
                    'previous': value_digest(original), 'feedback': feedback}:
                raise JournalIntegrityError('Campaign coding correction differs from the original operational outcome')
        else:
            original = result
        review_file = directory / ('recovery-review.json' if recovery else 'initial-review.json')
        implementation = result['implementation']
        admission = ImplementationAdmission.model_validate(implementation) if implementation else None
        if admission is None or not policy.live.allows_measurement(admission):
            if review_file.exists():
                raise JournalIntegrityError('Campaign reviewed a candidate without an eligible measurement seal')
            continue
        if recovery and original and original['implementation'] and original['implementation']['tree'] == admission.tree:
            if review_file.exists():
                raise JournalIntegrityError('A correction did not change the previous rejected tree')
            continue
        if policy.live.evaluates_before_review:
            measured_this_job = recorded and recorded['job'] == path.parent.name
            if measured_this_job and recorded != {
                    'cycle': cycle, 'job': path.parent.name, 'admission': admission.commitment}:
                raise JournalIntegrityError('Campaign measurement does not match its sealed implementation')
            if not measured_this_job or not (directory / 'result.json').exists():
                if review_file.exists():
                    raise JournalIntegrityError('Campaign reviewed before sealing its measurement')
                continue
        review = replay_review(root, base, owner, directory, admission, cycle, recovery, used_turns)
        if review_file.exists() and review != read_record(review_file):
            raise JournalIntegrityError('Campaign implementation review differs from the sealed response')
        if not recovery:
            initial_review = review
        if (directory / 'campaign-admission.json').exists():
            selected = read_record(directory / 'campaign-admission.json')
            if selected['job'] == path.parent.name and (not review_file.exists()
                    or review is None or review['verdict'] != 'faithful' or selected['cycle'] != cycle
                    or admission.disposition != 'passed'):
                raise JournalIntegrityError('Campaign admission differs from the verified independent review')


def replay_interpretation(root: Path, owner: StudyPlan, base: Path, cycle: int, plan: RoundPlan,
                          comparison: dict, used_turns: set[Path]) -> dict | None:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    previous: dict = {}
    for offset in range(policy.live.campaign.interpretation_requests):
        path = turn_path(base, cycle, 60 + offset)
        if not (path / 'outcome.json').exists():
            return None
        packet = interpretation_packet(owner, plan, comparison, previous)
        packet = with_previous_tool(packet, path, previous, rejection_root=root, include_rejected_handoff=True)
        previous = replay_turn(root, path, packet, interpretation_decoder(comparison))
        used_turns.add(path)
        if previous['status'] == 'accepted':
            return previous['result']
    return missing_interpretation()

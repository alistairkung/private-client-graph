"""Resume an untested contrast without reopening the historical campaign."""

from datetime import datetime
from math import ceil
from pathlib import Path
from typing import TYPE_CHECKING

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.protected_rsi import BaselineRecovery, BaselineSourceClock
from private_client_graph.research.benchmark_v5.providers import CaseProvider, Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest

from .authority import StudyPlan, open_grant, study_ledger
from .deepseek_reasoning import sealed_reason_completion, with_previous_tool
from .rsi_campaign_budget import experiment_budget, reasoning_budget
from .rsi_campaign_evidence import measurements
from .rsi_campaign_turn import replay_turn, role_turn, turn_path, typed_response, typed_tool
from .rsi_contracts import CampaignPolicy
from .rsi_team_contracts import CoordinatorDecision
from .tool_feedback import ToolValidationError

if TYPE_CHECKING:
    from .study import Study


_CHOOSE = 'decide_research'


def campaign_source_clock(source: Path) -> BaselineSourceClock:
    """Debit the historical campaign through terminal closure, including coding."""
    base = study_ledger(source) / 'coordinator'
    closes = sorted((base / 'turns').glob('*/outcome.json'))
    if not closes or not (base / 'terminal.json').is_file():
        raise JournalIntegrityError('The campaign has no sealed closing time')
    turn = closes[-1].parent
    response = ProviderResponse.model_validate(read_record(turn / 'response.json'))
    receipt, digest = sealed_reason_completion(source, turn, response)
    started = datetime.fromisoformat(read_record(base / 'grant.json')['authorized_at']).timestamp()
    closed = (base / 'terminal.json').stat().st_mtime
    if closed < datetime.fromisoformat(receipt['finished_at']).timestamp() or closed <= started:
        raise JournalIntegrityError('The source campaign terminal clock is inconsistent')
    return BaselineSourceClock(elapsed_seconds=ceil(closed - started), final_reason_completion=digest)


def verify_campaign_source(source: Path, original: StudyPlan, owner: StudyPlan,
                           recovery: BaselineRecovery) -> None:
    before, after = original.spec, owner.spec
    old, new = before.rsi_study, after.rsi_study
    assert old and old.live and new and new.live and new.live.campaign and owner.rsi_runtime and original.rsi_runtime
    prior, current = old.live.campaign, new.live.campaign
    if (prior is None or prior.continuation or not recovery.settled or old.live.baseline_recovery is not None
            or current.team != prior.team or current.capability_envelope != prior.capability_envelope
            or current.review_requests != prior.review_requests or current.interpretation_requests != prior.interpretation_requests
            or owner.rsi_runtime[0] != original.rsi_runtime[0]
            or new.model_copy(update={'repository': old.repository, 'coding_profile': old.coding_profile, 'live': old.live}) != old
            or new.live.model_copy(update={'campaign': prior, 'max_rounds': old.live.max_rounds,
                                           'baseline_recovery': None, 'acceptance_file': old.live.acceptance_file}) != old.live):
        raise JournalIntegrityError('Continuation may change only the bounded campaign and coding progress profile')
    clock = campaign_source_clock(source)
    if (recovery.source_clock is None or recovery.source_clock != clock or before.dispatch_window_seconds is None
            or after.dispatch_window_seconds is None or after.dispatch_window_seconds > before.dispatch_window_seconds - clock.elapsed_seconds
            or checksum((study_ledger(source) / 'coordinator' / 'terminal.json').read_bytes()) != recovery.source_terminal):
        raise JournalIntegrityError('Continuation exceeds the original unspent study time or changed its terminal seal')
    _retained_selection(source, original, current)


def _retained_selection(source: Path, original: StudyPlan, campaign: CampaignPolicy) -> tuple[list[dict], dict]:
    from .rsi_campaign_replay import verify_campaign
    from .rsi_implementation import verify_implementation
    from .rsi_rounds import job_key

    prior = original.spec.rsi_study
    continuation = campaign.continuation
    assert prior and prior.live and prior.live.campaign and continuation
    base = study_ledger(source) / 'coordinator'
    terminal = read_record(base / 'terminal.json')
    round_dirs = sorted(p.parent for p in (base / 'rounds').glob('*/plan.json'))
    if (terminal['reason'] not in ('limits_reached', 'no_useful_action') or (base / 'cancel.json').exists()
            or len(round_dirs) != 2 or any((row / 'result.json').exists() or (row / 'campaign-admission.json').exists()
                                          for row in round_dirs)
            or set(terminal['rounds']) != {row.name for row in round_dirs}
            or any((base / 'promotions').glob('*.json'))):
        raise JournalIntegrityError('Continuation requires two original untested rounds and no admitted treatment')
    baseline = read_record(base / 'fixed-baseline' / 'baseline-result.json')
    if {path.parent.name for path in (base / 'fixed-evaluations').glob('*/run.json')} != {prior.baseline}:
        raise JournalIntegrityError('Continuation donor has additional Evaluation work')
    closed = {row.name: read_record(row / 'closed.json') for row in round_dirs if (row / 'closed.json').exists()}
    partial = set(terminal['partial_rounds'])
    if set(closed) & partial or (set(closed) | partial) != {row.name for row in round_dirs}:
        raise JournalIntegrityError('The original campaign round closure differs from its terminal record')
    source_replay = verify_campaign(source, original, closed, [])
    selections = source_replay['selections']
    if len(selections) != 2 or value_digest(selections) != continuation.source_selections:
        raise JournalIntegrityError('The original selection record differs from the continuation commitment')
    expected_lineage = {'incumbent': prior.baseline, 'parent': prior.baseline,
                        'comparator': prior.baseline, 'additional_ancestry': []}
    for row in round_dirs:
        lineage = read_record(row / 'lineage.json')
        record = read_record(row / 'plan.json')
        if lineage != expected_lineage or record['lineage'] != value_digest(expected_lineage):
            raise JournalIntegrityError('An untested contrast is outside the original baseline lineage')
        keys = [job_key(row.name)]
        repair = job_key(row.name, recovery=True)
        if (base / repair / 'request.json').exists():
            keys.append(repair)
        for key in keys:
            retained = verify_implementation(source, base, original, key=key)
            if retained.implementation is None or retained.implementation.disposition == 'passed':
                raise JournalIntegrityError('Continuation requires settled unsuccessful original implementation receipts')
    return selections, baseline


def _context(owner: StudyPlan) -> tuple[dict, dict]:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign and policy.live.baseline_recovery
    source = policy.live.baseline_recovery.source_root
    original, _ = open_grant(source)
    selections, baseline = _retained_selection(source, original, policy.live.campaign)
    offered = {row['plan']['round_id']: row for row in selections}
    turns = study_ledger(source) / 'coordinator' / 'turns'
    analyses = {}
    for path in sorted(turns.glob('*/outcome.json')):
        row = read_record(path)
        if row['status'] == 'accepted' and row.get('tool') == 'submit_analysis':
            analyses[selections[int(path.parent.name) // 100]['plan']['round_id']] = row['result']
    context = {'baseline': measurements(baseline), 'prior_analyses': analyses,
               'prior_team_decisions': {key: {'plan': row['plan'], 'status': 'untested_operational_failure',
                                              'team_decision': row['decision'], 'proposal': row['proposal']}
                                        for key, row in offered.items()}}
    return offered, context


def _packet(owner: StudyPlan, context: dict, previous: dict) -> Packet:
    tool = typed_tool(_CHOOSE, CoordinatorDecision, 'Select one original untested round by ID or decline both.')
    schema = tool['function']['parameters']
    schema['properties']['proposal_id']['anyOf'][0]['enum'] = list(context['prior_team_decisions'])
    return Packet(stage='coordinate', route=owner.route, output_schema={}, tools=(tool,), prompt=(
        'The Analyst and Designer have already investigated these two comparisons. Their conclusions and '
        'the exact precommitments are supplied. Both hypotheses remain scientifically untested after coding '
        'stalled without changing files. As Coordinator, independently choose one unchanged contrast if it '
        'remains informative and implementable under the protected application scope, or decline both. '
        'Use a prior round ID as proposal_id and cite comparison or the relevant round ID. '
        'Return one decision tool call. Keep scientific thresholds, comparator and interventions unchanged.'),
        payload={**context, 'last_tool_result': previous})


def _decoder(offered: dict):
    def decode(packet: Packet, response: ProviderResponse) -> dict:
        action = typed_response(packet, response, CoordinatorDecision)
        assert isinstance(action, CoordinatorDecision)
        if (not set(action.evidence) <= {'comparison', *offered}
                or action.proposal_id is not None and action.proposal_id not in offered):
            raise ToolValidationError(_CHOOSE, field='proposal_id', code='unknown_retained_contrast',
                                      message='Use an advertised retained round ID and valid evidence, or decline.')
        return {'tool': _CHOOSE, 'result': action.model_dump(mode='json')}
    return decode


def _decision(owner: StudyPlan, base: Path, root: Path, dispatch) -> dict | None:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign and policy.live.campaign.continuation
    offered, context = _context(owner)
    previous: dict = {}
    for offset in range(policy.live.campaign.continuation.decision_requests):
        turn = turn_path(base, 0, offset)
        packet = with_previous_tool(_packet(owner, context, previous), turn, previous, rejection_root=root,
                                    include_rejected_handoff=True)
        result = dispatch(turn, packet, _decoder(offered), offset)
        if result is None:
            return None
        previous = result
        if result['status'] == 'accepted':
            decision = result['result']
            if decision['proposal_id'] is None:
                return {'state': 'declined', 'turns': offset + 1, 'interpretation': decision['interpretation'],
                        'decision': decision}
            selected = offered[decision['proposal_id']]
            return {'state': 'selected', 'turns': offset + 1, 'plan': selected['plan'],
                    'proposal': selected['proposal'], 'decision': decision}
    return {'state': 'exhausted', 'turns': policy.live.campaign.continuation.decision_requests,
            'interpretation': 'The retained experimental decision exhausted its correction allowance.'}


def select_retained(study: 'Study', reason: CaseProvider, cycle: Path) -> dict:
    receipt = cycle / 'selection.json'
    if receipt.exists():
        return read_record(receipt)
    policy = study.plan.spec.rsi_study
    assert policy and policy.live and policy.live.campaign and policy.live.campaign.continuation
    duration = policy.live.campaign.continuation.decision_requests

    def dispatch(turn, packet, decode, offset):
        hold = experiment_budget(study.plan) + reasoning_budget(study.plan, duration - offset - 1)
        return role_turn(study, turn, reason, packet, hold, decode)

    selected = _decision(study.plan, study.directory, study.root, dispatch)
    assert selected is not None
    put_record(receipt, selected)
    return selected


def replay_retained(root: Path, owner: StudyPlan, used_turns: set[Path]) -> dict | None:
    def replay(turn, packet, decode, _offset):
        if not (turn / 'outcome.json').is_file():
            return None
        used_turns.add(turn)
        return replay_turn(root, turn, packet, decode)

    return _decision(owner, study_ledger(root) / 'coordinator', root, replay)

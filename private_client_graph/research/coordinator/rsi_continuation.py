"""Read a closed RSI study's own Evidence for one authorized research decision."""

from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import Field

from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v5.contracts import Contract, Key, Text
from private_client_graph.research.benchmark_v5.evaluation import replay_bound_evaluation, verify_native_binding
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.git_store import git

from .authority import StudyPlan, open_grant, study_ledger, verify_capacity
from .contracts import Finish, RoundPlan
from .notebook import Notebook
from .rsi_contracts import DecisionContinuation, UntestedRound
from .rsi_diagnostics import case_failure_evidence
from .rsi_implementation import verify_implementation
from .rsi_rounds import job_key, verify_intervention_grant

if TYPE_CHECKING:
    from .study import Study


class ContinuationRead(Contract):
    section: Literal['round', 'case', 'observation']
    reference: Key = Field(description='An advertised round ID, development Case ID or original turn number as a string.')


class SelectRetainedIntervention(Contract):
    round_id: Key = Field(description='An original round marked untested_harness_failure.')
    rationale: Text = Field(description='Justify the selection using the completed comparison and any diagnostics inspected.')


def continuation_history(source: Path, *, expected: str | None = None) -> dict:
    """Project receipts from the completed recovery and its immediate research donor."""
    from .rsi_baseline_recovery import retained_recovery_round

    owner, _ = open_grant(source)
    policy = owner.spec.rsi_study
    live = policy.live if policy else None
    if live is None or live.retry_untested_round is None or live.baseline_recovery is None:
        raise JournalIntegrityError('Research continuation requires a completed retained Round 2 recovery')
    recovery, retry = live.baseline_recovery, live.retry_untested_round
    directory = _coordinator(source)
    terminal = read_record(directory / 'terminal.json')
    if (terminal['rounds'] != [retry.round_id] or terminal['partial_rounds']
            or {path.parent.name for path in (directory / 'rounds').glob('*/plan.json')} != {retry.round_id}
            or any((directory / 'promotions').glob('*.json'))):
        raise JournalIntegrityError('The recovered comparison must be terminal without a changed incumbent')
    verify_capacity(source, owner, terminal=True)
    prior_root = recovery.source_root
    prior, _ = open_grant(prior_root)
    prior_policy = prior.spec.rsi_study
    prior_dir = _coordinator(prior_root)
    assert policy is not None
    if (prior.digest != recovery.source_grant or prior_policy is None or prior_policy.fixed_snapshot != policy.fixed_snapshot
            or prior_policy.baseline != policy.baseline or prior.spec.approved_history or owner.spec.approved_history):
        raise JournalIntegrityError('Historical context must come from the same baseline-only fixed research chain')

    rounds = {}
    for path in sorted((prior_dir / 'rounds').glob('*/plan.json')):
        round_id = path.parent.name
        record = read_record(path)
        implementation = verify_implementation(prior_root, prior_dir, prior, key=job_key(round_id)).implementation
        if implementation is None:
            raise JournalIntegrityError('The original attempt has no sealed implementation')
        _, _, lineage = retained_recovery_round(prior_root, UntestedRound(
            round_id=round_id, precommitment=record['digest'], failed_implementation=implementation.commitment))
        rounds[round_id] = {'precommitment': record['digest'], 'plan': record['plan'], 'lineage': lineage,
                            'original_implementation': implementation.model_dump(mode='json'),
                            'original_disposition': read_record(path.with_name('closed.json'))}

    completed = directory / 'rounds' / retry.round_id
    original = rounds[retry.round_id]
    if (read_record(completed / 'plan.json') != read_record(prior_dir / 'rounds' / retry.round_id / 'plan.json')
            or read_record(completed / 'lineage.json') != original['lineage']):
        raise JournalIntegrityError('The completed recovery differs from the original scientific commitment')
    result = read_record(completed / 'result.json')
    admission = verify_implementation(source, directory, owner, key=job_key(retry.round_id)).implementation
    if (admission is None or admission.disposition != 'passed' or not admission.trusted_tests
            or admission.candidate != result['candidate'] or admission.parent != policy.baseline
            or result['precommitment'] != retry.precommitment or result['lineage'] != original['lineage']):
        raise JournalIntegrityError('The completed comparison lacks its verified independently admitted candidate')
    verify_intervention_grant(directory / job_key(retry.round_id) / 'grant.json', policy,
                              RoundPlan.model_validate(original['plan']), original['lineage'])
    left, right = _comparison_reports(source, result, policy.fixed_snapshot)
    patch = git(policy.repository, 'diff', '--no-ext-diff', '--no-textconv', admission.parent, admission.candidate, '--')
    if len(patch) > 9_000:
        raise JournalIntegrityError('The retained prompt change does not fit the approved bounded history')
    original['completed_recovery'] = {
        'admission': admission.model_dump(mode='json'), 'patch': patch.decode(),
        'baseline': _metrics(left), 'treatment': _metrics(right),
        'deltas': result['comparison']['deltas'], 'paired_bounds': result['bounds'],
        'hypothesis_disposition': result['hypothesis_disposition'], 'intervention_success': result['intervention_success'],
        'guardrails': result['guardrails'], 'standing_baseline_regression': result['standing_baseline_regression'],
        'promotion_eligibility': result['promotion_eligibility'],
    }
    notebook = Notebook(prior_dir)
    history = {'completed_round': retry.round_id, 'incumbent': policy.baseline, 'rounds': rounds,
               'observations': {str(turn): entry for turn, entry in notebook.entries.items()},
               'cases': {before['case_id']: {'baseline': case_failure_evidence(before),
                                           'treatment': case_failure_evidence(after)}
                         for before, after in zip(left['cases'], right['cases'], strict=True)}}
    if expected is not None and value_digest(history) != expected:
        raise JournalIntegrityError('Same-study research history differs from its approved digest')
    return history


def decision_history(source: Path, decision: DecisionContinuation) -> dict:
    """Use the completed experiment and, for a spent checkpoint, replay its eligible reads."""
    if not decision.progress_profile:
        return continuation_history(source, expected=decision.history_sha256)
    if decision.resume_team_proposal:
        from .rsi_team_replay import resumed_proposal_history

        history = resumed_proposal_history(source)
    elif decision.resume_team_handoff:
        from .rsi_team_replay import resumed_team_history

        history = resumed_team_history(source)
    else:
        history = resumed_decision_history(source)
    if value_digest(history) != decision.history_sha256:
        raise JournalIntegrityError('Checkpoint observations differ from the approved research history')
    return history


def resumed_decision_history(source: Path) -> dict:
    from .rsi_baseline_recovery import settled_source_clock

    owner, _ = open_grant(source)
    policy = owner.spec.rsi_study
    live = policy.live if policy else None
    if not live or not live.baseline_recovery or not live.decision_continuation:
        raise JournalIntegrityError('Decision observations require the original checkpoint and its donor')
    settled_source_clock(source, capped_checkpoint=True)
    history = continuation_history(live.baseline_recovery.source_root,
                                   expected=live.decision_continuation.history_sha256)
    directory = _coordinator(source)
    reads = [_replay_checkpoint_read(source, path, history)
             for path in sorted((directory / 'turns').glob('*/outcome.json'))
             if _is_checkpoint_read(read_record(path))]
    history['checkpoint_reads'] = reads
    if not _inherited_comparison_reads(history):
        raise JournalIntegrityError('The original decision checkpoint has no verified comparison observation')
    return history


def _is_checkpoint_read(outcome: dict) -> bool:
    return outcome.get('status') == 'accepted' and outcome.get('tool') == 'inspect_continuation'


def _replay_checkpoint_read(source: Path, path: Path, history: dict) -> dict:
    from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse

    from .agent import _decode
    from .deepseek_reasoning import sealed_reason_completion, verify_reason_request

    request = Packet.model_validate(read_record(path.with_name('request.json')))
    response = ProviderResponse.model_validate(read_record(path.with_name('response.json')))
    verify_reason_request(path.parent, request)
    sealed_reason_completion(source, path.parent, response)
    tool, action = _decode(response, tuple(tool['function']['name'] for tool in request.tools), rsi=True)
    outcome = read_record(path)
    if (tool != 'inspect_continuation' or not isinstance(action, ContinuationRead)
            or action.model_dump(mode='json') != outcome['arguments']
            or value_digest(outcome['result']) != value_digest(inspect_retained_context(history, action))):
        raise JournalIntegrityError('A retained checkpoint observation differs from its sealed native read')
    # Keep a small trustworthy recall handle. The full observation stays available via the existing tool.
    return {'turn': int(path.parent.name), 'status': 'accepted', 'tool': tool,
            'arguments': outcome['arguments'], 'observation': _checkpoint_summary(history, action)}


def _checkpoint_summary(history: dict, action: ContinuationRead) -> dict:
    if action.section == 'case':
        case = history['cases'][action.reference]
        return {arm: {key: value for key, value in diagnostic.items() if key == 'delivery' or key.endswith('_count')}
                for arm, diagnostic in case.items()}
    if action.section == 'round':
        round_ = history['rounds'][action.reference]
        completed = round_.get('completed_recovery')
        if completed:
            return {'scientific_disposition': completed['hypothesis_disposition'], 'deltas': completed['deltas']}
        return {'operational_disposition': round_['original_disposition']['verdict'],
                'scientific_disposition': 'untested'}
    return {'original_notebook_turn': action.reference}


def _inherited_comparison_reads(history: dict) -> list[int]:
    return [row['turn'] for row in history.get('checkpoint_reads', ())
            if _comparison_reference(row['arguments'], history['completed_round'])]


def _comparison_reference(arguments: dict, completed: str) -> bool:
    return arguments.get('section') == 'case' or arguments == {'section': 'round', 'reference': completed}


def _coordinator(root: Path) -> Path:
    directory = study_ledger(root) / 'coordinator'
    if directory.resolve() != directory or not directory.is_relative_to(root):
        raise JournalIntegrityError('Study history is outside its original owner custody')
    return directory


def _comparison_reports(source: Path, result: dict, snapshot_digest: str | None) -> tuple[dict, dict]:
    comparison = result['comparison']
    reports = []
    for arm in ('left', 'right'):
        retained = comparison[arm]
        bundle = Bundle.open(source / retained['run_id'])
        _, snapshot, _ = verify_native_binding(bundle)
        if snapshot.digest != snapshot_digest or snapshot.selection.purpose == 'untouched':
            raise JournalIntegrityError('Recursive research can inspect only the original development roster')
        report = replay_bound_evaluation(bundle, snapshot).model_dump(mode='json')
        if report != retained or report['state'] != 'complete':
            raise JournalIntegrityError('Historical arm differs from canonical replay')
        if tuple(row['case_id'] for row in report['cases']) != tuple(key for key, _ in snapshot.roster):
            raise JournalIntegrityError('Historical arm does not cover the pinned development Cases')
        reports.append(report)
    return reports[0], reports[1]


def _metrics(report: dict) -> dict:
    return {key: report[key] for key in ('run_id', 'graph_f1', 'evidence_adjusted_f1', 'proof_completion',
                                        'true_positive', 'false_positive', 'false_negative', 'evidence_state')}


def history_index(history: dict) -> dict:
    rounds = history['rounds']
    completed = history['completed_round']
    return {
        'completed_round': completed,
        'completed_result': {key: value for key, value in rounds[completed]['completed_recovery'].items()
                             if key != 'patch'},
        'rounds': {key: {'disposition': ('evaluated' if key == completed else 'untested_harness_failure'),
                         'primary_outcome': item['plan']['outcome']} for key, item in rounds.items()},
        'case_ids': list(history['cases']),
        'original_observations': {key: item['tool'] for key, item in history['observations'].items()},
    }


def inspect_retained_context(history: dict, action: ContinuationRead) -> dict:
    from .context import bounded
    from .tool_feedback import ToolValidationError

    sections = {'round': 'rounds', 'case': 'cases', 'observation': 'observations'}
    entries = history[sections[action.section]]
    if action.reference not in entries:
        raise ToolValidationError('inspect_continuation', field='reference', code='unknown_retained_reference',
                                  message='Choose a reference in study_status.rsi.continuation.')
    return {'section': action.section, 'reference': action.reference,
            'observation': bounded(entries[action.reference], 18000)}


def _comparison_reads(notebook: Notebook, completed: str) -> list[int]:
    return [turn for turn, row in notebook.entries.items()
            if row['tool'] == 'inspect_continuation'
            and _comparison_reference(row['arguments'], completed)]


def record_next_decision(study: 'Study', directory: Path, notebook: Notebook,
                         action: RoundPlan | SelectRetainedIntervention, *, team_decision: dict | None = None) -> dict:
    live = study.plan.spec.rsi_study
    if live is None or live.live is None or live.live.decision_continuation is None:
        raise ValueError('The owner did not authorize a next-intervention checkpoint')
    history = study.inherited_research
    completed = history['completed_round']
    reads = _comparison_reads(notebook, completed)
    inherited_reads = _inherited_comparison_reads(history)
    if not reads and not inherited_reads:
        raise ValueError('Inspect the completed round or any of its paired Case diagnostics before choosing')
    rounds = history['rounds']
    if isinstance(action, SelectRetainedIntervention):
        if action.round_id not in rounds or action.round_id == completed:
            raise ValueError('Choose an original untested round. The evaluated round cannot be recovered again')
        selected = rounds[action.round_id]
        proposal = {'kind': 'retain_untested_intervention', 'round_id': action.round_id,
                    'precommitment': selected['precommitment'], 'rationale': action.rationale}
    else:
        if action.round_id in rounds or action.exploratory:
            raise ValueError('Use a distinct round ID and a formal comparison for the new hypothesis')
        proposal = {'kind': 'new_intervention_proposal', 'round_id': action.round_id,
                    'proposal': study._commit_round(action, retain=False)}
    record = {'research_decision': True, 'proposal': proposal, 'completed_round': completed,
              'history_sha256': live.live.decision_continuation.history_sha256,
              'supporting_comparison_turns': reads, 'decision_turn': int(directory.name)}
    if live.live.decision_continuation.progress_profile:
        record['inherited_comparison_turns'] = inherited_reads
    if team_decision is not None:
        record['team_decision'] = team_decision
    put_record(study.directory / 'recursive-decision.json', record)
    return record


def verify_decision(root: Path, directory: Path, owner: StudyPlan) -> dict | None:
    from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse

    from .agent import _decode
    from .deepseek_reasoning import sealed_reason_completion, verify_reason_request
    from .rsi_tooling import FixedRoundTerms

    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.decision_continuation and policy.live.baseline_recovery
    live = policy.live
    continuation = live.decision_continuation
    assert continuation is not None and live.baseline_recovery is not None
    history = decision_history(live.baseline_recovery.source_root, continuation)
    if continuation.team:
        from .rsi_team_replay import verify_team

        return verify_team(root, directory, owner, history)
    path = directory / 'recursive-decision.json'
    if not path.exists():
        terminal_path = directory / 'terminal.json'
        if terminal_path.exists():
            terminal = read_record(terminal_path)
            if terminal['reason'] == 'decision_recorded':
                raise JournalIntegrityError('The retained terminal decision has no scientific proposal')
            if continuation.progress_profile and terminal['reason'] == 'no_useful_action':
                _verify_declined_decision(root, directory, terminal)
        return None
    record = read_record(path)
    turn_index = record['decision_turn']
    turn = directory / 'turns' / f'{turn_index:06d}'
    receipt = read_record(turn / 'outcome.json')
    completed = history['completed_round']
    reads = [read for read in _comparison_reads(Notebook(directory), completed) if read < turn_index]
    inherited_reads = _inherited_comparison_reads(history)
    if (record.get('inherited_comparison_turns', []) != inherited_reads
            or record['history_sha256'] != continuation.history_sha256 or record['completed_round'] != completed
            or not (reads or inherited_reads) or reads != record['supporting_comparison_turns'] or receipt.get('status') != 'accepted'
            or receipt.get('result') != record):
        raise JournalIntegrityError('The scientific proposal differs from its retained comparison and decision turn')
    def decoded(index: int):
        directory_turn = directory / 'turns' / f'{index:06d}'
        request = Packet.model_validate(read_record(directory_turn / 'request.json'))
        response = ProviderResponse.model_validate(read_record(directory_turn / 'response.json'))
        verify_reason_request(directory_turn, request)
        sealed_reason_completion(root, directory_turn, response)
        references = {'baseline': policy.baseline, 'incumbent': history['incumbent']}
        return _decode(response, tuple(tool['function']['name'] for tool in request.tools), rsi=True,
                       references=references, fixed_terms=FixedRoundTerms(
                           owner.spec.desired_cases, live.judge_calls_per_architecture, live.evaluation_seconds))

    chosen_tool, action = decoded(turn_index)
    if chosen_tool != receipt.get('tool') or action.model_dump(mode='json') != receipt.get('arguments'):
        raise JournalIntegrityError('The recursive decision differs from its sealed native tool call')
    for index in reads:
        tool, observation = decoded(index)
        observed = read_record(directory / 'turns' / f'{index:06d}' / 'outcome.json')
        if (tool != 'inspect_continuation' or not isinstance(observation, ContinuationRead)
                or value_digest(observed['result']) != value_digest(inspect_retained_context(history, observation))):
            raise JournalIntegrityError('The decision cited an unverified comparison observation')
    proposal = record['proposal']
    if proposal['kind'] == 'new_intervention_proposal':
        round_record = proposal['proposal']
        if (receipt.get('tool') != 'commit_round' or receipt['arguments'] != round_record['plan']
                or value_digest(round_record['plan']) != round_record['digest']
                or proposal['round_id'] in history['rounds']):
            raise JournalIntegrityError('The new proposal differs from the native round commitment')
    elif (proposal['kind'] != 'retain_untested_intervention' or receipt.get('tool') != 'select_retained_intervention'
          or receipt['arguments'] != {'round_id': proposal['round_id'], 'rationale': proposal['rationale']}
          or proposal['round_id'] == completed
          or proposal['precommitment'] != history['rounds'][proposal['round_id']]['precommitment']):
        raise JournalIntegrityError('The retained intervention selection differs from its original commitment')
    return record



def _verify_declined_decision(root: Path, directory: Path, terminal: dict) -> None:
    from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse

    from .agent import _decode
    from .deepseek_reasoning import sealed_reason_completion, verify_reason_request

    paths = sorted((directory / 'turns').glob('*/outcome.json'))
    if not paths:
        raise JournalIntegrityError('A voluntary closure requires a sealed Coordinator interpretation')
    last = paths[-1]
    outcome = read_record(last)
    packet = Packet.model_validate(read_record(last.with_name('request.json')))
    response = ProviderResponse.model_validate(read_record(last.with_name('response.json')))
    verify_reason_request(last.parent, packet)
    sealed_reason_completion(root, last.parent, response)
    tool, action = _decode(response, tuple(item['function']['name'] for item in packet.tools), rsi=True)
    if (tool != 'finish' or not isinstance(action, Finish) or action.reason != terminal['reason']
            or action.interpretation != terminal['interpretation'] or outcome.get('tool') != tool
            or outcome.get('status') != 'accepted' or outcome.get('result') != terminal
            or outcome.get('arguments') != action.model_dump(mode='json')):
        raise JournalIntegrityError('Voluntary closure differs from the sealed Coordinator interpretation')

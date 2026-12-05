"""Verify and adopt a stopped fixed RSI baseline without reopening its grant."""

from datetime import datetime
from math import ceil
from pathlib import Path

from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.benchmark_v5.evaluation import EvaluationResult, replay_bound_evaluation, verify_native_binding
from private_client_graph.research.benchmark_v5.evidence import assessment_directory
from private_client_graph.research.benchmark_v5.protected_rsi import (
    BaselineRecovery, GraphPublication, LiveGraphBinding, publish_rsi_graph, read_rsi_publication, runtime_digest,
)
from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.snapshot import Snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, put_record, read_record
from private_client_graph.research.live_accounting import read_run_authorization
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import Plan, Receipt, open_plan, read_receipt, reservation_snapshot

from .authority import StudyPlan, available, open_grant, provider_available, study_ledger, verify_capacity
from .deepseek_reasoning import sealed_reason_completion, verify_reason_request
from .contracts import RoundPlan
from .rsi_contracts import UntestedRound
from .rsi_implementation import verify_implementation
from .rsi_rounds import baseline_runtime, job_key, verify_intervention_grant


def recovery_source(root: Path, owner: StudyPlan, snapshot: Snapshot, recovery: BaselineRecovery) -> GraphPublication:
    """Check the original baseline, remaining authority and exact donor assessment."""
    source = recovery.source_root
    if (recovery.destination_root != root or not source.is_absolute() or source.resolve() != source or source in (root, *root.parents)
            or root in source.parents or not source.is_dir() or source.stat().st_mode & 0o077
            or source.parent.stat().st_mode & 0o077):
        raise JournalIntegrityError('Baseline recovery requires a separate owner-only source study')
    try:
        original, _ = open_grant(source)
        ledger = study_ledger(source)
        if not ledger.is_relative_to(source) or ledger.resolve() != ledger:
            raise JournalIntegrityError('Source accounting is outside the original study custody')
        _verify_source_study(source, ledger / 'coordinator', original, owner, recovery)
        policy = owner.spec.rsi_study
        assert policy is not None and policy.live is not None
        if policy.live.campaign and (continuation := policy.live.campaign.continuation):
            if continuation.rejected_selection:
                return _verify_source_evaluation(source, snapshot, recovery, True)
            return _verify_source_evaluation(source, snapshot, recovery, False, direct_settled=True)
        return _verify_source_evaluation(source, snapshot, recovery,
                                         policy.live.retry_untested_round is not None or policy.live.decision_continuation is not None
                                         or policy.live.confirmed_execution is not None)
    except (OSError, ValueError, KeyError) as error:
        raise JournalIntegrityError(f'Baseline recovery source could not be verified: {error}') from error


def _verify_source_study(source: Path, directory: Path, original: StudyPlan, owner: StudyPlan,
                         recovery: BaselineRecovery) -> None:
    before, after = original.spec, owner.spec
    policy, current = before.rsi_study, after.rsi_study
    if (original.digest != recovery.source_grant or policy is None or policy.live is None
            or current is None or current.live is None
            or current.live.baseline_recovery != recovery or owner.route != original.route):
        raise JournalIntegrityError('Baseline recovery differs from the original and replacement grants')
    retry = current.live.retry_untested_round
    decision = current.live.decision_continuation
    confirmed = current.live.confirmed_execution
    resume = confirmed is not None and confirmed.resume_before_coding
    extra_seconds = confirmed.additional_dispatch_seconds if confirmed else 0
    policy_changes = {'repository': policy.repository, 'live': policy.live}
    live_changes: dict[str, object] = {'acceptance_file': policy.live.acceptance_file,
                                       'baseline_recovery': policy.live.baseline_recovery}
    campaign = current.live.campaign and current.live.campaign.continuation
    if campaign:
        from .rsi_campaign_continuation import verify_campaign_source

        verify_campaign_source(source, original, owner, recovery)
        policy_changes.update(coding_profile=policy.coding_profile)
        live_changes.update(campaign=policy.live.campaign, max_rounds=policy.live.max_rounds)
    elif retry is not None:
        if current.coding_profile != 'compacting-v1' or policy.live.retry_untested_round:
            raise JournalIntegrityError('Implementation recovery requires the compacting coding profile and an original failed attempt')
        policy_changes.update(coding_profile=policy.coding_profile, implementation_attempts=policy.implementation_attempts,
                              implementation_seconds=policy.implementation_seconds)
        live_changes.update(max_rounds=policy.live.max_rounds, retry_untested_round=None)
        retained_recovery_round(source, retry)
    elif confirmed is not None:
        if (current.coding_profile != 'compacting-v1' or not owner.rsi_runtime or not original.rsi_runtime
                or owner.rsi_runtime[0] != original.rsi_runtime[0]):
            raise JournalIntegrityError('Confirmed execution must retain the original compacting profile and live contract')
        live_changes.update(decision_continuation=policy.live.decision_continuation,
                            confirmed_execution=policy.live.confirmed_execution if resume else None)
    elif decision is not None and decision.resume_team_proposal:
        donor = policy.live.decision_continuation
        if current.coding_profile != 'compacting-v1' or not donor or not donor.team:
            raise JournalIntegrityError('Proposal correction requires the original specialized team and coding profile')
        live_changes.update(decision_continuation=donor)
    elif decision is not None and decision.resume_team_handoff:
        donor = policy.live.decision_continuation
        if current.coding_profile != 'compacting-v1' or not donor or not donor.team or not decision.team:
            raise JournalIntegrityError('Analyst handoff recovery requires the original specialized team')
        paid = sum(read_record(item)['kind'] == 'reasoning' for item in (directory / 'capacity').glob('*.json'))
        if (decision.reasoning_calls > donor.reasoning_calls - paid or decision.team.design > donor.team.design
                or decision.team.selection > donor.team.selection):
            raise JournalIntegrityError('Handoff recovery exceeds the unused team allowance')
        live_changes.update(decision_continuation=donor)
    elif decision is not None and decision.progress_profile:
        if (current.coding_profile != 'compacting-v1' or policy.live.decision_continuation is None
                or policy.live.decision_continuation.progress_profile is not None
                or decision.reasoning_calls > policy.live.decision_continuation.reasoning_calls):
            raise JournalIntegrityError('Progress-aware continuation requires the original capped decision checkpoint')
        live_changes.update(decision_continuation=policy.live.decision_continuation)
    elif decision is not None:
        if current.coding_profile != 'compacting-v1' or policy.live.retry_untested_round is None:
            raise JournalIntegrityError('Decision continuation requires the completed implementation recovery profile')
        live_changes.update(retry_untested_round=policy.live.retry_untested_round, decision_continuation=None)
    elif owner.rsi_runtime != original.rsi_runtime:
        raise JournalIntegrityError('Baseline-only recovery requires the original RSI runtime')
    unchanged = {
        'rsi_study': policy, 'attempts': before.attempts, 'max_usd': before.max_usd,
        'provider_limits': before.provider_limits, 'dispatch_window_seconds': before.dispatch_window_seconds,
    }
    if (after.model_copy(update=unchanged) != before or after.dispatch_window_seconds is None
            or before.dispatch_window_seconds is None or after.dispatch_window_seconds > before.dispatch_window_seconds + extra_seconds
            or current.model_copy(update=policy_changes) != policy
            or current.live.model_copy(update=live_changes) != policy.live):
        raise JournalIntegrityError('Replacement changed original study commitments')
    if resume:
        _verify_before_coding_stop(source, directory, original, owner, recovery)
    elif not campaign:
        _verify_source_termination(source, directory, policy.live.baseline_recovery, recovery,
                                   before.dispatch_window_seconds, after.dispatch_window_seconds,
                                   retry=retry, decision=decision is not None,
                                   capped_checkpoint=bool(decision and decision.progress_profile),
                                   team_handoff=bool(decision and decision.resume_team_handoff),
                                   team_proposal=bool(decision and decision.resume_team_proposal) or confirmed is not None,
                                   execution_extension=extra_seconds)
    verify_capacity(source, original, terminal=True)
    providers = provider_available(source, original)
    if (providers is None or after.provider_limits is None or not after.provider_limits.fits(providers)
            or not after.budget.fits(available(source, original))):
        raise JournalIntegrityError('Replacement exceeds the unused original study authority')
    record = read_record(directory / 'fixed-baseline' / 'baseline-run.json')
    result = directory / 'fixed-baseline' / 'baseline-result.json'
    if confirmed:
        baseline = read_record(result)
        if ((confirmed.guardrails.minimum_true_positives, confirmed.guardrails.maximum_false_positives)
                != (baseline['true_positive'], baseline['false_positive'])):
            raise JournalIntegrityError('Confirmed count guardrails must match the sealed comparator')
    if (record['run_id'] != recovery.source_run or record['publication'] != recovery.source_publication
            or record['pair'] is not None or record['comparison'] is not None
            or checksum(result.read_bytes()) != recovery.source_result):
        raise JournalIntegrityError('Baseline recovery differs from the original independent Evaluation')


def _verify_before_coding_stop(source: Path, directory: Path, original: StudyPlan, owner: StudyPlan,
                               recovery: BaselineRecovery) -> None:
    """Validate an unused execution grant for a separately approved fresh window."""
    from .rsi_confirmed import confirmed_round

    prior, current = original.spec.rsi_study, owner.spec.rsi_study
    assert prior and prior.live and current and current.live and current.live.confirmed_execution
    old, new = prior.live.confirmed_execution, current.live.confirmed_execution
    parent = prior.live.baseline_recovery
    if (old is None or old.resume_before_coding or parent is None or recovery.source_clock is not None
            or new.model_copy(update={'resume_before_coding': None,
                                      'additional_dispatch_seconds': old.additional_dispatch_seconds}) != old
            or owner.spec.dispatch_window_seconds != new.additional_dispatch_seconds
            or owner.spec.budget != original.spec.budget or owner.spec.provider_limits != original.spec.provider_limits
            or owner.rsi_runtime != original.rsi_runtime or current.repository != prior.repository
            or current.live.acceptance_file != prior.live.acceptance_file):
        raise JournalIntegrityError('Before-coding recovery must preserve the confirmed experiment and its unused allowance')
    if read_record(_replacement_claim_path(parent)) != {'replacement_grant': original.digest}:
        raise JournalIntegrityError('The original confirmed execution does not own its source authority')

    terminal = directory / 'terminal.json'
    expected = {'reason': 'limits_reached', 'interpretation': 'The native Run window exceeds the remaining study deadline',
                'rounds': [old.round_id], 'partial_rounds': [old.round_id]}
    round_dir = directory / 'rounds' / old.round_id
    if (checksum(terminal.read_bytes()) != recovery.source_terminal or read_record(terminal) != expected
            or list((directory / 'rounds').glob('*/plan.json')) != [round_dir / 'plan.json']
            or (directory / 'cancel.json').exists() or any((directory / 'promotions').glob('*.json'))
            or any(directory.glob(job_key(old.round_id))) or any(directory.glob('rsi-graph-*'))
            or any((directory.parent / 'reservations').glob('*.json'))
            or any((round_dir / name).exists() for name in ('result.json', 'closed.json', 'treatment-run.json'))
            or available(source, original) != original.spec.budget):
        raise JournalIntegrityError('Recovery requires the sealed time stop before coding or any provider use')
    _, plan, lineage = confirmed_round(original)
    if read_record(round_dir / 'plan.json') != plan or read_record(round_dir / 'lineage.json') != lineage:
        raise JournalIntegrityError('Stopped round differs from its confirmed plan or Git lineage')


def _verify_source_termination(source: Path, directory: Path, prior: BaselineRecovery | None, recovery: BaselineRecovery,
                               original_seconds: int, replacement_seconds: int, *,
                               retry: UntestedRound | None, decision: bool = False,
                               capped_checkpoint: bool = False, team_handoff: bool = False,
                               team_proposal: bool = False, execution_extension: int = 0) -> None:
    terminal = directory / 'terminal.json'
    outcome = read_record(terminal)
    if (checksum(terminal.read_bytes()) != recovery.source_terminal or outcome['partial_rounds']
            or (directory / 'cancel.json').exists()):
        raise JournalIntegrityError('Recovery requires a sealed source termination without partial rounds')
    rounds = {path.parent.name for path in (directory / 'rounds').glob('*/plan.json')}
    if retry is None and not decision and (outcome['rounds'] or rounds):
        raise JournalIntegrityError('Baseline recovery requires a sealed termination without an experimental round')
    if retry is not None and (retry.round_id not in rounds or rounds != set(outcome['rounds'])
                              or any((directory / 'promotions').glob('*.json'))):
        raise JournalIntegrityError('Coding recovery requires a closed round in an unpromoted source study')
    if not recovery.settled:
        if (prior is not None or recovery.carried_judgments or recovery.source_clock is not None
                or outcome['reason'] not in ('limits_reached', 'baseline_evaluation_failed')
                or any((directory / 'turns').glob('*/request.json'))):
            raise JournalIntegrityError('Baseline recovery requires a sealed pre-research termination')
        return
    if team_proposal:
        expected_termination = 'decision_recorded'
    elif team_handoff:
        expected_termination = 'progress_limit'
    else:
        expected_termination = 'limits_reached' if capped_checkpoint else 'no_useful_action'
    if prior is None or prior.settled != (retry is not None or decision or team_proposal) or outcome['reason'] != expected_termination:
        raise JournalIntegrityError('Settled baseline handoff requires the closed recovery study')
    minimum_elapsed, completion_digest = settled_source_clock(source, capped_checkpoint=capped_checkpoint,
                                                             team_handoff=team_handoff, team_proposal=team_proposal)
    clock = recovery.source_clock
    if clock is None or clock.final_reason_completion != completion_digest or clock.elapsed_seconds < minimum_elapsed:
        raise JournalIntegrityError('Settled baseline handoff requires the approved used-time debit and sealed closing receipt')
    if replacement_seconds > original_seconds - clock.elapsed_seconds + execution_extension:
        raise JournalIntegrityError('Settled baseline handoff exceeds the remaining dispatch window')
    kinds = {'evaluation', 'reasoning'}
    if retry is not None or (decision and not capped_checkpoint):
        kinds.add('rsi_implementation')
    if decision and not capped_checkpoint:
        kinds.add('rsi_graph')
    if any(read_record(path)['kind'] not in kinds for path in (directory / 'capacity').glob('*.json')):
        raise JournalIntegrityError('The source dispatched work outside the approved recovery path')


def settled_source_clock(source: Path, *, capped_checkpoint: bool = False, team_handoff: bool = False,
                         team_proposal: bool = False) -> tuple[int, str]:
    """Verify the last native decision as a lower bound for the owner's sealed time debit."""
    directory = study_ledger(source) / 'coordinator'
    terminal = read_record(directory / 'terminal.json')
    turns = sorted((directory / 'turns').glob('*/outcome.json'))
    if not turns:
        raise JournalIntegrityError('Settled handoff is missing the retained closing decision')
    if team_handoff:
        from .rsi_team_replay import exhausted_analyst_handoff

        last = exhausted_analyst_handoff(source)
    else:
        last = turns[-1]
    outcome = read_record(last)
    expected = terminal
    legal_tools: tuple[str, ...] = ('finish',)
    if terminal['reason'] == 'decision_recorded':
        expected = read_record(directory / 'recursive-decision.json')
        legal_tools = ('decide_research',) if team_proposal else ('commit_round', 'select_retained_intervention')
    if capped_checkpoint and not (team_handoff or team_proposal):
        _verify_capped_checkpoint(source, directory, terminal, turns)
    elif not team_handoff and (outcome.get('tool') not in legal_tools or outcome.get('status') != 'accepted' or outcome.get('result') != expected):
        raise JournalIntegrityError('Settled handoff does not bind the last native decision to its termination')
    request = Packet.model_validate(read_record(last.with_name('request.json')))
    verify_reason_request(last.parent, request)
    observed = ProviderResponse.model_validate(read_record(last.with_name('response.json')))
    receipt, digest = sealed_reason_completion(source, last.parent, observed)
    started = datetime.fromisoformat(read_record(directory / 'grant.json')['authorized_at'])
    elapsed = (datetime.fromisoformat(receipt['finished_at']) - started).total_seconds()
    if elapsed < 0:
        raise JournalIntegrityError('Closing reasoning receipt predates the source dispatch window')
    return ceil(elapsed), digest


def _verify_capped_checkpoint(source: Path, directory: Path, terminal: dict, turns: list[Path]) -> None:
    original, _ = open_grant(source)
    policy = original.spec.rsi_study
    decision = policy.live.decision_continuation if policy and policy.live else None
    if (decision is None or decision.progress_profile or len(turns) != decision.reasoning_calls
            or terminal['reason'] != 'limits_reached'
            or terminal['interpretation'] != 'The continuation reached its authorized reasoning request limit'
            or terminal['rounds'] or terminal['partial_rounds'] or (directory / 'cancel.json').exists()
            or (directory / 'recursive-decision.json').exists() or any((directory / 'rounds').glob('*/plan.json'))
            or any((directory / 'promotions').glob('*.json'))):
        raise JournalIntegrityError('Continuation needs an exhausted decision checkpoint with no experimental advance')
    holds = {path.stem for path in (directory / 'capacity').glob('*.json') if read_record(path)['kind'] == 'reasoning'}
    if holds != {f'reason-{turn.parent.name}' for turn in turns}:
        raise JournalIntegrityError('Exhausted checkpoint turns differ from the settled reasoning inventory')
    verify_capacity(source, original, terminal=True)


def retained_recovery_round(source: Path, retry: UntestedRound) -> tuple[RoundPlan, dict, dict]:
    """Bind one closed, unevaluated implementation failure to its original scientific plan."""
    owner, _ = open_grant(source)
    policy = owner.spec.rsi_study
    if policy is None or policy.live is None:
        raise JournalIntegrityError('An implementation retry requires a fixed live source study')
    directory = study_ledger(source) / 'coordinator'
    path = directory / 'rounds' / retry.round_id
    record = read_record(path / 'plan.json')
    lineage = read_record(path / 'lineage.json')
    plan = RoundPlan.model_validate(record['plan'])
    if (plan.round_id != retry.round_id or plan.intervention is None or record['digest'] != retry.precommitment
            or value_digest(record['plan']) != retry.precommitment or record['lineage'] != value_digest(lineage)
            or lineage != {'incumbent': policy.baseline, 'parent': policy.baseline, 'comparator': policy.baseline,
                           'additional_ancestry': []}
            or any((path / name).exists() for name in ('result.json', 'treatment-run.json', 'treatment-result.json'))
            or read_record(path / 'closed.json')['verdict'] != 'inconclusive'):
        raise JournalIntegrityError('The recovered round must be closed, unchanged and untested against the sealed baseline')
    key = job_key(plan.round_id)
    verify_intervention_grant(directory / key / 'grant.json', policy, plan, lineage)
    implementation = verify_implementation(source, directory, owner, key=key).implementation
    if (implementation is None or implementation.commitment != retry.failed_implementation
            or implementation.disposition != 'harness_failed' or implementation.tree != policy.baseline_tree
            or implementation.trusted_tests is not None):
        raise JournalIntegrityError('The original candidate must have failed implementation before any admitted change')
    return plan, record, lineage


def _verify_source_evaluation(source: Path, snapshot: Snapshot, recovery: BaselineRecovery,
                              from_recovery_study: bool, *, direct_settled: bool = False) -> GraphPublication:
    path = source / recovery.source_run
    evidence = assessment_directory(source, recovery.source_run)
    if (path.resolve() != path or evidence.resolve() != evidence or not path.is_dir() or not evidence.is_dir()
            or any(item.is_symlink() for directory in (path, evidence) for item in directory.rglob('*'))):
        raise JournalIntegrityError('Baseline recovery requires native receipts inside the source custody')
    publication = read_rsi_publication(source, recovery.source_publication)
    prior = publication.baseline_recovery
    if ((prior is not None) != (recovery.settled and not direct_settled)
            or (prior is not None and prior.settled != from_recovery_study)
            or publication.live is None or publication.live.grant != recovery.source_grant):
        raise JournalIntegrityError('Baseline recovery requires the original graph publication and grant')
    bundle = Bundle.open(path)
    evaluation, original_snapshot, _ = verify_native_binding(bundle)
    read_run_authorization(bundle, 'v5-authorized')
    report_path = path / 'v5-report.json'
    report = EvaluationResult.model_validate(read_record(report_path))
    if (original_snapshot != snapshot or evaluation.request.rsi_pair is not None
            or evaluation.request.protected_rsi_graph != recovery.source_publication
            or checksum(report_path.read_bytes()) != recovery.source_result
            or report.run_id != recovery.source_run or report.graph_state != 'complete'):
        raise JournalIntegrityError('Baseline recovery requires the native baseline on the exact development snapshot')
    assessment, digest, receipts = _source_receipts(evidence)
    if digest != recovery.source_assessment or assessment.inputs.extractor_run != recovery.source_run:
        raise JournalIntegrityError('Donor Evidence assessment differs from the frozen recovery source')
    if _receipt_digest(receipts) != recovery.source_receipts:
        raise JournalIntegrityError('Original Evidence receipts differ from the approved recovery inventory')
    if recovery.settled:
        if (report.state != 'complete' or report.evidence_state not in ('complete', 'complete_with_failures')
                or report.execution_stop or len(receipts) != len(assessment.payable)
                or len(assessment.comparisons) != recovery.reused_judgments + recovery.carried_judgments
                or replay_bound_evaluation(bundle, snapshot).model_dump(mode='json') != report.model_dump(mode='json')):
            raise JournalIntegrityError('Settled baseline differs from complete canonical source replay')
        return publication
    stopped = read_record(path / 'v5-stop.json')
    if (report.state != 'partial' or report.evidence_state != 'pending' or stopped['reason'] != report.execution_stop
            or len(assessment.payable) != recovery.reused_judgments + recovery.payable_judgments
            or assessment.reused or assessment.carried_failures):
        raise JournalIntegrityError('Baseline recovery requires the stopped native baseline assessment')
    errors = [receipt for receipt in receipts.values() if receipt.provider_error is not None]
    if (len(errors) != 1 or errors[0].provider_error != 'LengthFinishReasonError'
            or errors[0].response is not None or errors[0].provider_status_code is not None):
        raise JournalIntegrityError('Baseline recovery requires exactly one recorded unmetered SDK output-limit failure')
    return publication


def _source_receipts(evidence: Path) -> tuple[Plan, str, dict[str, Receipt]]:
    plan, digest, task = open_plan(evidence)
    reservations = reservation_snapshot(plan, digest, task)
    receipts = {item.id: receipt for item in plan.payable
                if (receipt := read_receipt(evidence, plan, item, reservations)) is not None}
    return plan, digest, receipts


def _receipt_digest(receipts: dict[str, Receipt]) -> str:
    return value_digest({identity: receipt.model_dump(mode='json') for identity, receipt in receipts.items()})


def source_receipt_digest(evidence: Path) -> str:
    """Bind the exact original verified provider outcomes in the owner preflight."""
    _, _, receipts = _source_receipts(evidence)
    return _receipt_digest(receipts)


def _replacement_claim_path(recovery: BaselineRecovery) -> Path:
    # Keep the transfer alongside the original study, outside its immutable journal.
    path = recovery.source_root.parent / f'.rsi-baseline-replacement-{recovery.source_grant}.json'
    if path.is_symlink():
        raise JournalIntegrityError('Baseline replacement claim is outside trusted custody')
    return path


def claim_replacement(owner: StudyPlan, recovery: BaselineRecovery) -> None:
    """Consume the source's replacement entitlement once, permitting identical crash recovery."""
    path = _replacement_claim_path(recovery)
    lock = path.with_suffix('.lock')
    if lock.is_symlink():
        raise JournalIntegrityError('Baseline replacement lock is outside trusted custody')
    with locked(lock):
        record = {'replacement_grant': owner.digest}
        if path.exists() and read_record(path) != record:
            raise JournalIntegrityError('The original study remaining authority already belongs to another replacement')
        put_record(path, record)


def publish_recovered_graphs(root: Path, owner: StudyPlan, binding: LiveGraphBinding, snapshot: Snapshot,
                             recovery: BaselineRecovery) -> str:
    source = recovery_source(root, owner, snapshot, recovery)
    publication = GraphPublication(admission=runtime_digest(binding.runtime), snapshot=snapshot.digest,
        observations=source.observations, live=binding, baseline_recovery=recovery)
    return publish_rsi_graph(root, publication, approved_digest=publication.digest)


def verify_recovered_graphs(root: Path, publication: GraphPublication, snapshot: Snapshot) -> None:
    # The new graph binding authorizes only a judge-only operation. All graph
    # observations and receipts remain in the original grant.
    from .rsi_live_graphs import _GraphJob, _check_job

    owner, _ = open_grant(root)
    policy = owner.spec.rsi_study
    binding, recovery = publication.live, publication.baseline_recovery
    if (policy is None or policy.live is None or recovery is None or binding is None
            or policy.live.baseline_recovery != recovery or binding.runtime != baseline_runtime(policy)
            or publication.admission != runtime_digest(binding.runtime)):
        raise JournalIntegrityError('The recovered graph is outside the authorized independent baseline')
    _check_job(_GraphJob(root, owner, binding), snapshot, require_current_runtime=False)
    claim = _replacement_claim_path(recovery)
    if not claim.is_file() or read_record(claim) != {'replacement_grant': owner.digest}:
        raise JournalIntegrityError('Recovered baseline has no matching source authority transfer')
    source = recovery_source(root, owner, snapshot, recovery)
    if source.live is None or source.live.runtime != binding.runtime or source.observations != publication.observations:
        raise JournalIntegrityError('Recovered graph observations differ from the original graph receipts')

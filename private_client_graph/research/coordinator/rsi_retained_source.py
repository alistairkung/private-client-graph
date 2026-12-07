"""Verify immutable source custody for evaluation of retained RSI implementations."""
from pathlib import Path
import re

from private_client_graph.graph import build_canonical_state
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v5.evaluation import EvaluationResult, replay_bound_evaluation, verify_native_binding
from private_client_graph.research.benchmark_v5.protected_rsi import GraphPublication as ProtectedGraphPublication, read_rsi_publication, runtime_digest
from private_client_graph.research.benchmark_v5.snapshot import Snapshot, load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, read_record
from private_client_graph.research.live_accounting import read_run_authorization
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi.execution import Admission
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.contracts import Digest
from private_client_graph.rsi.test_authority import (
    IndependentAcceptance, TestAuthority, TrustedTestReceipt, check_baseline,
)
from .authority import StudyPlan, open_grant, study_ledger
from .rsi_acceptance import live_acceptance
from .rsi_contracts import ImplementationAdmission, RetainedAttempt, RetainedMeasurements
from .rsi_implementation import implementation_job, verify_implementation
from .rsi_rounds import baseline_runtime, verify_intervention_grant

_ATTEMPT_JOB = re.compile(r'^rsi-live-implementation-(?:repair-)?([a-zA-Z0-9_-]{1,80})$')


def verify_scope(owner: StudyPlan, snapshot: Snapshot) -> None:
    """Bind recovery to an immutable source campaign or one sealed untested round."""
    policy = owner.spec.rsi_study
    live = policy.live if policy else None
    retained = live.retained_measurements if live else None
    if retained is None:
        raise JournalIntegrityError('Retained-measurement authority is required')
    source, destination = retained.source_root, retained.destination_root
    if (not source.is_absolute() or source.resolve() != source or not source.is_dir()
            or source.stat().st_mode & 0o077 or source.parent.stat().st_mode & 0o077
            or destination == source or destination in source.parents
            or source in destination.parents):
        raise JournalIntegrityError('Retained source and destination require separate owner-only custody')
    try:
        ledger = study_ledger(source)
        grant_path = ledger / 'coordinator' / 'grant.json'
        if (not ledger.is_relative_to(source) or not _private_file(grant_path)):
            raise JournalIntegrityError('Retained source grant requires owner-only file custody')
        original, _ = open_grant(source)
        source_policy = original.spec.rsi_study
        source_live = source_policy.live if source_policy else None
        if (original.digest != retained.source_grant
                or source_policy is None or source_live is None or source_policy.mode != 'fixed'
                or source_live.campaign is None or source_live.retained_measurements is not None
                or original.route != owner.route):
            raise JournalIntegrityError('Retained source grant or terminal record differs from its frozen authority')
        assert policy is not None and live is not None
        _verify_wallet(original, owner)
        if (source_policy.baseline != policy.baseline or source_policy.baseline_tree != policy.baseline_tree
                or source_policy.image != policy.image or source_policy.fixed_snapshot != snapshot.digest
                or policy.fixed_snapshot != snapshot.digest or source_policy.regression_tests != policy.regression_tests
                or source_live.acceptance_sha256 != live.acceptance_sha256
                or not _private_file(source_live.acceptance_file) or not _private_file(live.acceptance_file)
                or live_acceptance(source_policy) != live_acceptance(policy)):
            raise JournalIntegrityError('Retained measurement changed the original runtime, snapshot, or acceptance manifest')
        original_snapshot = verify_snapshot(source, source_policy.fixed_snapshot)
        if original_snapshot != snapshot:
            raise JournalIntegrityError('Retained source snapshot differs from the authorized destination snapshot')
        base = ledger / 'coordinator'
        baseline = read_record(base / 'fixed-baseline' / 'baseline-run.json')
        if (baseline.get('run_id') != retained.source_baseline
                or baseline.get('publication') != retained.source_publication
                or baseline.get('pair') is not None or baseline.get('comparison') is not None):
            raise JournalIntegrityError('Retained baseline identity differs from the owner inventory')
        _verify_attempt_inventory(base, retained)
        for attempt in retained.attempts:
            source_attempt(owner, attempt)
        source_baseline(owner, snapshot)
    except JournalIntegrityError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise JournalIntegrityError(f'Retained source scope failed verification: {error}') from error


def _verify_wallet(original: StudyPlan, owner: StudyPlan) -> None:
    if original.spec.rolling_funding is None or original.spec.rolling_funding != owner.spec.rolling_funding:
        raise JournalIntegrityError('Retained measurement must preserve the original shared wallet and its holds')


def _private_file(path: Path) -> bool:
    return path.resolve() == path and path.is_file() and not path.stat().st_mode & 0o077


def _verify_attempt_inventory(base: Path, retained: RetainedMeasurements) -> None:
    attempts = retained.attempts
    if retained.source_round_closure is None:
        terminal = base / 'terminal.json'
        if (not _private_file(terminal) or checksum(terminal.read_bytes()) != retained.source_terminal
                or read_record(terminal).get('reason') != 'limits_reached'):
            raise JournalIntegrityError('Retained source terminal record differs from its frozen authority')
        actual = {path.name for path in base.glob('rsi-live-implementation-*')
                  if path.is_dir() and (path / 'grant.json').is_file()}
        if len(attempts) != 6 or actual != {item.job for item in attempts}:
            raise JournalIntegrityError('Retained attempt inventory must match all six original implementation jobs')
    else:
        round_id = attempts[0].round_id
        expected = {f'rsi-live-implementation-{round_id}', f'rsi-live-implementation-repair-{round_id}'}
        if {item.job for item in attempts} != expected:
            raise JournalIntegrityError('Acceptance recovery requires the initial and correction jobs of the closed round')
    for item in attempts:
        match = _ATTEMPT_JOB.fullmatch(item.job)
        if match is None or item.round_id != match.group(1):
            raise JournalIntegrityError('Retained attempt job does not match its sealed round identity')
        if (item.repository.is_symlink() or not item.repository.is_dir() or item.repository.resolve() != item.repository
                or item.repository.stat().st_mode & 0o077):
            raise JournalIntegrityError('Retained candidate repository is not isolated owner-only custody')


def source_attempt(owner: StudyPlan, attempt: RetainedAttempt) -> tuple[ImplementationAdmission, Admission, Path]:
    """Return the exact implementation, checked runtime and immutable source round."""
    policy = owner.spec.rsi_study
    retained = policy.live.retained_measurements if policy and policy.live else None
    if retained is None or retained.by_job(attempt.job) != attempt:
        raise JournalIntegrityError('Implementation is outside the frozen retained-attempt inventory')
    try:
        original, _ = open_grant(retained.source_root)
        original_policy = original.spec.rsi_study
        if original.digest != retained.source_grant or original_policy is None:
            raise JournalIntegrityError('Retained source grant differs from the owner binding')
        base = study_ledger(retained.source_root) / 'coordinator'
        job = base / attempt.job
        round_dir = base / 'rounds' / attempt.round_id
        if (job.is_symlink() or round_dir.is_symlink() or not job.is_dir() or not round_dir.is_dir()
                or attempt.repository.is_symlink() or attempt.repository.resolve() != attempt.repository):
            raise JournalIntegrityError('Retained attempt escaped its sealed source custody')
        closed = round_dir / 'closed.json'
        if (attempt.comparator != original_policy.baseline or attempt.parent != original_policy.baseline
                or not _private_file(closed) or read_record(closed).get('hypothesis_disposition') != 'untested'
                or (round_dir / 'result.json').exists()
                or (retained.source_round_closure is not None
                    and checksum(closed.read_bytes()) != retained.source_round_closure)):
            raise JournalIntegrityError('Retained recovery requires an untested round against the original sealed baseline')
        plan_record, lineage = read_record(round_dir / 'plan.json'), read_record(round_dir / 'lineage.json')
        from .contracts import RoundPlan
        round_plan = RoundPlan.model_validate(plan_record['plan'])
        if (round_plan.round_id != attempt.round_id or round_plan.intervention is None
                or value_digest(round_plan.model_dump(mode='json')) != plan_record['digest']
                or plan_record['digest'] != attempt.commitment or value_digest(lineage) != plan_record['lineage']
                or value_digest(lineage) != attempt.lineage or lineage.get('comparator') != attempt.comparator):
            raise JournalIntegrityError('Retained attempt differs from its exact committed plan and lineage')
        verify_intervention_grant(job / 'grant.json', original_policy, round_plan, lineage)
        outcome = verify_implementation(retained.source_root, base, original, key=attempt.job)
        seal = read_record(job / 'seal.json')
        admission = outcome.implementation
        if seal.get('attempt') != attempt.attempt:
            raise JournalIntegrityError('Retained implementation attempt identity differs from its seal')
        expected_status = 'tests_failed' if attempt.acceptance_recheck else 'passed'
        if (admission is None or admission.disposition != expected_status or not admission.trusted_tests
                or admission.commitment != attempt.implementation
                or (admission.candidate, admission.parent, admission.tree) != (attempt.candidate, attempt.parent, attempt.tree)):
            raise JournalIntegrityError('Retained candidate lacks the exact trusted implementation seal')
        from .rsi_contracts import RsiImplementationGrant
        implementation_grant = RsiImplementationGrant.model_validate(read_record(job / 'grant.json'))
        original_repository = implementation_grant.repository
        if (original_repository.is_symlink() or not original_repository.is_dir()
                or original_repository.resolve() != original_repository):
            raise JournalIntegrityError('Original implementation repository left its sealed custody')
        if git(attempt.repository, 'remote').decode().strip():
            raise JournalIntegrityError('Staged retained repository must not have network remotes')
        parents = git(attempt.repository, 'rev-list', '--parents', '-n', '1', attempt.candidate).decode().split()
        tree = git(attempt.repository, 'rev-parse', f'{attempt.candidate}^{{tree}}').decode().strip()
        if parents != [attempt.candidate, attempt.parent] or tree != attempt.tree:
            raise JournalIntegrityError('Retained candidate Git lineage differs from its sealed commit')
        tests_document = read_record(job / 'trusted-tests.json')
        target = Admission.model_validate(tests_document['target'])
        receipt = TrustedTestReceipt.model_validate(tests_document)
        if (value_digest(tests_document) != attempt.trusted_tests or admission.trusted_tests != attempt.trusted_tests
                or (target.candidate, target.parent, target.tree, target.image, target.implementation_attempt)
                   != (attempt.candidate, attempt.parent, attempt.tree, original_policy.image, attempt.attempt)):
            raise JournalIntegrityError('Retained trusted-test receipt differs from its sealed target')
        authority = implementation_grant.test_authority
        if authority is None:
            raise JournalIntegrityError('Retained implementation is missing independent acceptance authority')
        check_baseline(original_repository, authority)
        check_baseline(attempt.repository, authority)
        original_commitment = implementation_job(base, original, key=attempt.job).commitment
        historically_admitted = receipt.admitted(authority, original_commitment, target)
        if attempt.acceptance_recheck:
            _verify_acceptance_recheck(retained, attempt, receipt, authority, original_commitment)
        elif not historically_admitted:
            raise JournalIntegrityError('Retained independent acceptance checks no longer pass')
        return admission, target, round_dir
    except JournalIntegrityError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise JournalIntegrityError(f'Retained implementation failed verification: {error}') from error


def acceptance_recheck_path(retained: RetainedMeasurements, attempt: RetainedAttempt) -> Path:
    return retained.destination_root.parent / 'acceptance-rechecks' / f'{attempt.attempt}.json'


def _verify_acceptance_recheck(retained: RetainedMeasurements, attempt: RetainedAttempt,
                               original: TrustedTestReceipt, authority: TestAuthority, commitment: Digest) -> None:
    if not isinstance(original.acceptance, IndependentAcceptance) or all(original.acceptance.scenarios.values()):
        raise JournalIntegrityError('Acceptance recovery requires the original acceptance failure')
    path = acceptance_recheck_path(retained, attempt)
    if not _private_file(path) or path.parent.stat().st_mode & 0o077:
        raise JournalIntegrityError('Acceptance recheck requires owner-only custody outside the workspaces')
    document = read_record(path)
    receipt = TrustedTestReceipt.model_validate(document)
    if value_digest(document) != attempt.acceptance_recheck:
        raise JournalIntegrityError('Acceptance recheck differs from the authorized receipt')
    receipt.verify_scope(authority, commitment, original.target)


def source_baseline(owner: StudyPlan, snapshot: Snapshot) -> ProtectedGraphPublication:
    """Return the exact provider-free empty baseline graph after canonical replay."""
    policy = owner.spec.rsi_study
    retained = policy.live.retained_measurements if policy and policy.live else None
    if retained is None:
        raise JournalIntegrityError('Retained-measurement authority is required')
    try:
        source = retained.source_root
        original, _ = open_grant(source)
        original_policy = original.spec.rsi_study
        if (original.digest != retained.source_grant or original_policy is None
                or original_policy.fixed_snapshot != snapshot.digest):
            raise JournalIntegrityError('Retained baseline is not bound to the authorized fixed snapshot')
        source_snapshot = verify_snapshot(source, original_policy.fixed_snapshot)
        if source_snapshot != snapshot:
            raise JournalIntegrityError('Retained baseline snapshot differs from the destination roster')
        base = study_ledger(source) / 'coordinator'
        record = read_record(base / 'fixed-baseline' / 'baseline-run.json')
        if record.get('run_id') != retained.source_baseline or record.get('publication') != retained.source_publication:
            raise JournalIntegrityError('Retained baseline differs from its frozen run and publication')
        publication = read_rsi_publication(source, retained.source_publication)
        runtime = baseline_runtime(original_policy)
        if (publication.snapshot != snapshot.digest or publication.admission != runtime_digest(runtime)
                or publication.pair is not None or publication.live is None
                or publication.live.grant != original.digest or publication.live.round_id is not None
                or publication.baseline_recovery is not None or publication.retained_baseline is not None):
            raise JournalIntegrityError('Retained source baseline is not the exact original unpaired graph')
        run_path = source / retained.source_baseline
        bundle = Bundle.open(run_path)
        evaluation_plan, bound_snapshot, _ = verify_native_binding(bundle)
        read_run_authorization(bundle, 'v5-authorized')
        stored_report = read_record(run_path / 'v5-report.json')
        EvaluationResult.model_validate(stored_report)
        replay = replay_bound_evaluation(bundle, bound_snapshot)
        if replay.model_dump(mode='json') != stored_report:
            raise JournalIntegrityError('Retained source baseline report differs from canonical replay')
        report = replay.model_dump(mode='json')
        if (report.get('run_id') != retained.source_baseline or report.get('snapshot') != snapshot.digest
                or report.get('state') != 'complete' or report.get('graph_state') != 'complete'
                or report.get('operations', {}).get('protected_rsi_graph') != retained.source_publication
                or report.get('operations', {}).get('attempts') != 0
                or evaluation_plan.request.rsi_pair is not None
                or evaluation_plan.request.protected_rsi_graph != retained.source_publication
                or bound_snapshot != snapshot
                or report.get('graph_f1') != 0.0 or report.get('evidence_adjusted_f1') != 0.0):
            raise JournalIntegrityError('Retained source baseline differs from canonical zero-score replay')
        cases = load_cases(source, source_snapshot)
        if set(publication.observations) != {case.case_id for case in cases}:
            raise JournalIntegrityError('Retained baseline does not cover the exact frozen Case roster')
        for case in cases:
            observation = publication.observations[case.case_id]
            if (observation.outcome != 'scored' or observation.prediction is None or observation.paid_calls != 0
                    or observation.provider_attempts or observation.exchanges):
                raise JournalIntegrityError('Retained baseline must be a scored zero-paid observation for every Case')
            state = build_canonical_state(observation.prediction.relationships, sources=case.reference.sources)
            if state.entities or state.relationships or state.evidence:
                raise JournalIntegrityError('Retained baseline is not the sealed empty-graph starting architecture')
        return publication
    except JournalIntegrityError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise JournalIntegrityError(f'Retained baseline failed verification: {error}') from error

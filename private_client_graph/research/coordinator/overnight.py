"""Owner authority for one sequential, independently admitted LangGraph study."""

from argparse import ArgumentParser, Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
from time import sleep
from typing import Literal

import yaml

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.case import preflight_case
from private_client_graph.research.benchmark_v5.contracts import CaseRequest, Contract, ModelRoute
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, private_root, put_record, read_record
from private_client_graph.research.evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT
from private_client_graph.research.retained_inputs import value_digest

from .authority import (
    CHECKPOINT_JUDGMENTS_PER_ARM, REPOSITORY, Budget, Design, OvernightDelegation, ProviderLimits, StudyPlan, StudySpec,
    _case_path_capacity, authorize_study, open_grant, preview_study,
)
from .overnight_review import AUTHOR_ATTEMPTS, REVIEW_ATTEMPTS, REVIEW_ROUTE
from .study import _arm_budget, study_directory, verify_study

_PROTOCOLS = REPOSITORY / 'research/protocols'
Phase = Literal['checkpoint', 'execution']
_PHASES: tuple[Phase, ...] = ('checkpoint', 'execution')
_RECOVERY_RETRIES_WITHOUT_PROGRESS = 5


class OvernightPlan(Contract):
    protocol: Literal['pcg-arh-overnight-v1'] = 'pcg-arh-overnight-v1'
    root: Path
    revision: str
    checkpoint: StudySpec
    author_route: ModelRoute
    review_route: ModelRoute
    review_attempts: int
    recovery_retries_without_progress: int
    execution_template: dict
    provider_limits: ProviderLimits
    budget: Budget
    input_tokens: int
    output_tokens: int
    dispatch_seconds: int

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def preview(root: Path) -> OvernightPlan:
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError('Use a canonical absolute overnight study root')
    checkpoint = StudySpec.model_validate(yaml.safe_load(
        (_PROTOCOLS / 'benchmark-v5-arh-prospective-precommitment.yml').read_text()))
    execution = yaml.safe_load((_PROTOCOLS / 'benchmark-v5-arh-prospective-execution.example.yml').read_text())
    baseline = preview_study(checkpoint)
    case = preflight_case(CaseRequest.model_validate(execution['case_policy']))
    path = _case_path_capacity(case, staged=False)
    cases = execution['standalone_execution']['maximum_commissions']
    reasoning = execution['standalone_execution']['reasoning_attempts']
    execution_providers = ProviderLimits.model_validate(execution['provider_limits'])
    author = AUTHOR_ATTEMPTS * baseline.route.reservation
    review = REVIEW_ATTEMPTS * REVIEW_ROUTE.reservation
    designs = [Design.model_validate(row) for row in execution['permitted_designs']]
    evaluations = [_arm_budget(design, execution['desired_cases'], CHECKPOINT_JUDGMENTS_PER_ARM) for design in designs]
    judge_attempts = len(designs) * CHECKPOINT_JUDGMENTS_PER_ARM
    graph_attempts = sum(arm.attempts for arm in evaluations) - judge_attempts
    if (execution['attempts'] != cases * path.attempts + reasoning + graph_attempts + judge_attempts
            or execution_providers.deepseek != sum(arm.usd for arm in evaluations)
            or execution_providers.openrouter != cases * path.usd + reasoning * baseline.route.reservation):
        raise ValueError('The prospective profile does not match the reserved execution paths')
    assert checkpoint.dispatch_window_seconds and checkpoint.provider_limits
    provider_limits = ProviderLimits(openrouter=execution_providers.openrouter + author + review,
                                     deepseek=execution_providers.deepseek)
    return OvernightPlan(
        root=root, revision=baseline.revision, checkpoint=checkpoint, execution_template=execution,
        author_route=baseline.route, review_route=REVIEW_ROUTE, review_attempts=REVIEW_ATTEMPTS,
        recovery_retries_without_progress=_RECOVERY_RETRIES_WITHOUT_PROGRESS,
        provider_limits=provider_limits,
        budget=Budget(attempts=AUTHOR_ATTEMPTS + REVIEW_ATTEMPTS + execution['attempts'],
                      usd=provider_limits.openrouter + provider_limits.deepseek),
        input_tokens=(cases * path.input_tokens + (AUTHOR_ATTEMPTS + reasoning) * baseline.route.input_limit
                      + REVIEW_ATTEMPTS * REVIEW_ROUTE.input_limit + graph_attempts * AGENT_INPUT_LIMIT + judge_attempts * JUDGE_INPUT_LIMIT),
        output_tokens=(cases * path.output_tokens + (AUTHOR_ATTEMPTS + reasoning) * baseline.route.output_limit
                       + REVIEW_ATTEMPTS * REVIEW_ROUTE.output_limit + graph_attempts * AGENT_OUTPUT_LIMIT + judge_attempts * JUDGE_OUTPUT_LIMIT),
        dispatch_seconds=checkpoint.dispatch_window_seconds + execution['dispatch_window_seconds'],
    )


def _grant(root: Path) -> tuple[OvernightPlan, dict]:
    if root.resolve() != root or not root.is_dir() or root.stat().st_mode & 0o077:
        raise JournalIntegrityError('The overnight grant requires its private canonical root')
    row = read_record(root / 'overnight-grant.json')
    plan = OvernightPlan.model_validate(row['plan'])
    if row['digest'] != plan.digest or plan.root != root or not row['approval_reference'].strip():
        raise JournalIntegrityError('Overnight authority differs from the exact approved commitment')
    return plan, row


def validate_delegation(root: Path, child: StudyPlan, approval_reference: str) -> None:
    delegation = child.spec.overnight
    assert delegation is not None
    parent, row = _grant(delegation.root)
    path = parent.root / f'{delegation.phase}-delegation.json'
    if (parent.digest != delegation.grant or child.revision != parent.revision
            or root.resolve() != parent.root / delegation.phase
            or approval_reference != _approval(parent, row) or not path.is_file()
            or read_record(path) != {'parent_grant': parent.digest, 'child_grant': child.digest}):
        raise JournalIntegrityError('Child authority differs from its exact overnight delegation')


def phase_deadline(delegation: OvernightDelegation) -> datetime:
    plan, row = _grant(delegation.root)
    seconds = plan.checkpoint.dispatch_window_seconds if delegation.phase == 'checkpoint' else plan.dispatch_seconds
    assert seconds is not None
    return datetime.fromisoformat(row['authorized_at']) + timedelta(seconds=seconds)


def approved_review(checkpoint_root: Path, grant: StudyPlan, commitment: dict) -> dict:
    decisions = sorted((study_directory(checkpoint_root) / 'reviews').glob('*/decision.json'))
    if not decisions:
        raise JournalIntegrityError('The checkpoint has no independent scientific admission')
    row = read_record(decisions[-1])
    if row['precommitment'] != commitment['digest'] or row['decision'] != 'approved':
        raise JournalIntegrityError('Independent approval differs from the selected plan')
    return {'checkpoint_grant': grant.digest, 'precommitment': commitment['digest'], 'decision': 'approved',
            'reviewer': f'{REVIEW_ROUTE.model} via {REVIEW_ROUTE.provider}', 'rationale': row['rationale']}


def _checkpoint_spec(plan: OvernightPlan) -> StudySpec:
    spec = plan.checkpoint.model_dump(mode='json')
    assert plan.checkpoint.provider_limits
    dollars = plan.checkpoint.provider_limits.openrouter + REVIEW_ATTEMPTS * REVIEW_ROUTE.reservation
    return StudySpec.model_validate(spec | {
        'overnight': OvernightDelegation(root=plan.root, grant=plan.digest, phase='checkpoint'),
        'attempts': AUTHOR_ATTEMPTS + REVIEW_ATTEMPTS, 'max_usd': dollars,
        'provider_limits': ProviderLimits(openrouter=dollars),
    })


def _execution_spec(plan: OvernightPlan, commitment: dict, *, publish: bool) -> StudySpec:
    root = plan.root / 'checkpoint'
    grant, _ = open_grant(root)
    review = approved_review(root, grant, commitment)
    review_path = plan.root / 'scientific-approval.json'
    if publish:
        put_record(review_path, review)
    if read_record(review_path) != review:
        raise JournalIntegrityError('The execution approval differs from the retained independent decision')
    policy = plan.execution_template['standalone_execution'] | {
        'precommitment': commitment['digest'], 'independent_review': checksum(review_path.read_bytes()),
        'prospective': {'checkpoint_root': root, 'checkpoint_grant': grant.digest, 'review': review_path},
    }
    return StudySpec.model_validate(plan.execution_template | {
        'standalone_execution': policy,
        'overnight': OvernightDelegation(root=plan.root, grant=plan.digest, phase='execution'),
    })


def _approval(plan: OvernightPlan, row: dict) -> str:
    return f"Overnight owner grant {plan.digest} ({row['approval_reference']})"


def _delegate(plan: OvernightPlan, row: dict, spec: StudySpec, phase: Phase) -> None:
    if (plan.root / 'cancel.json').exists():
        raise ValueError('The overnight owner cancelled dispatch')
    child = preview_study(spec)
    delegation = child.spec.overnight
    assert delegation is not None
    if phase == 'execution':
        policy = child.spec.standalone_execution
        assert policy is not None
        round_plan = child.standalone_round()
        minimum_seconds = (policy.maximum_commissions * child.spec.commissioning_policy().limits.seconds
                           + 2 * round_plan.run_seconds + policy.reasoning_attempts * child.route.timeout_seconds)
        if phase_deadline(delegation) - datetime.now(timezone.utc) <= timedelta(seconds=minimum_seconds):
            raise ValueError('The remaining overnight window cannot protect the full admitted execution path')
    put_record(plan.root / f'{phase}-delegation.json', {'parent_grant': plan.digest, 'child_grant': child.digest})
    authorize_study(plan.root / phase, child.spec, approved_digest=child.digest, approval_reference=_approval(plan, row))


def _run_child(plan: OvernightPlan, phase: Phase, env_file: Path) -> dict:
    from .__main__ import _dispatch

    root = plan.root / phase
    status = _dispatch(Namespace(action='run', root=root, env_file=env_file))
    previous_progress = None
    retries = 0
    while not status['terminal']:
        workflow = status['workflow']
        interrupts = workflow.get('operator_interrupts', ())
        if not interrupts or any(row['reason'] != 'transient_local_io' for row in interrupts):
            break
        progress = value_digest([workflow['phase'], workflow['operations'], status['budget'], status['round_progress']])
        retries = retries + 1 if progress == previous_progress else 0
        if retries >= plan.recovery_retries_without_progress:
            break
        previous_progress = progress
        # Bound local backoff by the native dispatch window.
        deadline = datetime.fromisoformat(workflow['dispatch_deadline'])
        seconds_left = (deadline - datetime.now(timezone.utc)).total_seconds()
        if retries and seconds_left > 0:
            sleep(min(2 ** (retries - 1), seconds_left))
        status = _dispatch(Namespace(action='resume', root=root, env_file=env_file))
    return status


def run(root: Path, env_file: Path) -> dict:
    from .__main__ import _clean_checkout, _provider_keys

    _clean_checkout()
    plan, row = _grant(root)
    if preview(root) != plan:
        raise ValueError('Use the overnight grant’s exact reviewed execution revision')
    with locked(root / '.overnight.lock'):
        if (root / 'cancel.json').exists():
            return _status(plan, verify=False)
        if not all(_provider_keys(env_file)):
            raise ValueError('Overnight execution requires both authorized provider credentials before dispatch')
        if not _issued(plan, 'checkpoint'):
            _delegate(plan, row, _checkpoint_spec(plan), 'checkpoint')
        checkpoint = _run_child(plan, 'checkpoint', env_file)
        if not checkpoint['terminal'] or checkpoint['terminal']['reason'] != 'precommitment_recorded':
            return _status(plan, verify=False)
        if not _issued(plan, 'execution'):
            commitment = verify_study(root / 'checkpoint')['precommitment']
            _delegate(plan, row, _execution_spec(plan, commitment, publish=True), 'execution')
        _run_child(plan, 'execution', env_file)
        return _status(plan, verify=False)


def _issued(plan: OvernightPlan, phase: Phase) -> bool:
    root = plan.root / phase
    marker = root / 'live-task.json'
    if not marker.is_file():
        return False
    ledger = Path(read_record(marker)['ledger'])
    if not (ledger / 'coordinator' / 'grant.json').is_file():
        return False
    child, _ = open_grant(root)
    expected = OvernightDelegation(root=plan.root, grant=plan.digest, phase=phase)
    if child.spec.overnight != expected:
        raise JournalIntegrityError('An overnight phase contains a grant outside the owner mandate')
    return True


def _status(plan: OvernightPlan, *, verify: bool) -> dict:
    from .__main__ import _dispatch

    root = plan.root
    phases = {phase: _dispatch(Namespace(action='verify' if verify else 'status', root=root / phase))
              for phase in _PHASES if _issued(plan, phase)}
    if verify:
        for phase in phases:
            child, _ = open_grant(root / phase)
            spec = (_execution_spec(plan, phases['checkpoint']['precommitment'], publish=False)
                    if phase == 'execution' else _checkpoint_spec(plan))
            if child.spec != spec and child != preview_study(spec):
                raise JournalIntegrityError('The child grant differs from the frozen overnight envelope')
    result = {'overnight': plan.digest, 'cancelled': (root / 'cancel.json').exists(), 'phases': phases}
    if verify and 'checkpoint' in phases:
        proposals = _proposal_history(study_directory(root / 'checkpoint'))
        result['scientific_proposals'] = proposals
        if not phases['checkpoint']['precommitment'] and proposals:
            result['best_available_proposal'] = min(proposals, key=_review_preference)['commitment']['digest']
    return result


def _proposal_history(directory: Path) -> list[dict]:
    proposals = []
    for path in sorted((directory / 'turns').glob('*/proposal.json')):
        review = directory / 'reviews' / path.parent.name / 'decision.json'
        proposals.append({'turn': int(path.parent.name), 'commitment': read_record(path),
                          'review': read_record(review) if review.is_file() else None})
    return proposals


def _review_preference(proposal: dict) -> tuple[int, int, int, int]:
    review = proposal['review'] or {}
    findings = review.get('findings', ())
    return (int(review.get('decision') not in ('approved', 'revise')),
            sum(row['severity'] == 'blocking' for row in findings),
            sum(row['severity'] == 'reviewable' for row in findings), -proposal['turn'])


def main() -> None:
    from .__main__ import _clean_checkout, _dispatch

    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('preflight')
    authorize = commands.add_parser('authorize')
    authorize.add_argument('--approve-digest', required=True)
    authorize.add_argument('--approval-reference', required=True)
    commands.add_parser('run').add_argument('--env-file', type=Path, default=REPOSITORY / '.env')
    for action in ('status', 'verify', 'cancel'):
        commands.add_parser(action)
    args = parser.parse_args()
    root = args.root
    try:
        if args.action in ('preflight', 'authorize'):
            plan = preview(root)
            result = {'digest': plan.digest, **plan.model_dump(mode='json')}
            if args.action == 'authorize':
                _clean_checkout()
                if args.approve_digest != plan.digest or not args.approval_reference.strip():
                    raise ValueError('Owner approval must bind the exact overnight plan')
                private_root(root)
                with locked(root / '.overnight.lock'):
                    path = root / 'overnight-grant.json'
                    if path.exists():
                        retained, row = _grant(root)
                        if retained != plan or row['approval_reference'] != args.approval_reference:
                            raise ValueError('The overnight owner grant cannot be replaced')
                    else:
                        if any((root / phase).exists() for phase in _PHASES):
                            raise ValueError('Use a fresh overnight root without existing phase custody')
                        put_record(path, {'digest': plan.digest, 'plan': plan.model_dump(mode='json'),
                                          'approval_reference': args.approval_reference,
                                          'authorized_at': datetime.now(timezone.utc).isoformat()})
        elif args.action == 'run':
            result = run(root, args.env_file)
        else:
            plan, _ = _grant(root)
            if args.action == 'cancel':
                put_record(root / 'cancel.json', {'reason': 'owner_cancelled'})
                for phase in reversed(_PHASES):
                    if _issued(plan, phase):
                        _dispatch(Namespace(action='cancel', root=root / phase))
            result = _status(plan, verify=args.action == 'verify')
    except (OSError, ValueError) as error:
        parser.exit(2, f'Overnight ARH: {error}\n')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

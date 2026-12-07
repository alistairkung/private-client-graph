"""RSI-specific custody and lineage within native Coordinator rounds."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from pydantic import TypeAdapter

from private_client_graph.research.benchmark_v5.comparison import ComparisonPlan, ConfigurationChange, freeze_comparison
from private_client_graph.research.benchmark_v5.contracts import Key
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, EvaluationResult, continue_evaluation, preflight_evaluation, submit_evaluation,
)
from private_client_graph.research.benchmark_v5.protected_rsi import (
    GraphPublication, ProtectedPair, precommit_rsi_pair, publish_rsi_graph, runtime_digest,
)
from private_client_graph.research.benchmark_v5.snapshot import Snapshot, load_cases
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.semantic_evidence.assessment import Judge
from private_client_graph.rsi.contracts import OWNER_LIMITED_PROFILES, CodingResources, ImplementationRequest
from private_client_graph.rsi.execution import Admission, Completion, Observation, execute
from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.test_authority import TestAuthority

from .authority import RSI_IMPLEMENTATION, Budget, StudyPlan, open_grant, reserve_capacity
from .contracts import RoundPlan
from .rsi_acceptance import live_acceptance
from .rsi_contracts import ImplementationAdmission, RsiImplementationGrant, RsiStudyPolicy
from .rsi_implementation import ImplementationTransport, verify_implementation


@dataclass(frozen=True, repr=False)
class GraphTransport:
    completion: Completion
    model: str = 'deepseek-flash'


_RECOVERY_PREFIX = 'repair-'


def job_key(round_id: str, *, recovery: bool = False) -> str:
    return f'{RSI_IMPLEMENTATION}-{_RECOVERY_PREFIX if recovery else ""}{round_id}'


def job_round(key: str, policy: RsiStudyPolicy) -> tuple[str, bool]:
    identity = key.removeprefix(f'{RSI_IMPLEMENTATION}-')
    recovery = bool(policy.live and policy.live.campaign and identity.startswith(_RECOVERY_PREFIX))
    return TypeAdapter(Key).validate_python(identity.removeprefix(_RECOVERY_PREFIX) if recovery else identity), recovery


def selected_job(directory: Path, round_id: str, policy: RsiStudyPolicy) -> str:
    if policy.live and policy.live.campaign:
        receipt_name = 'campaign-measurement.json' if policy.live.evaluates_before_review else 'campaign-admission.json'
        selected = directory / 'rounds' / round_id / receipt_name
        if selected.exists():
            key = read_record(selected)['job']
            if key not in (job_key(round_id), job_key(round_id, recovery=True)):
                raise JournalIntegrityError('Campaign admission names a different implementation round')
            return key
    return job_key(round_id)


def _campaign_admitted(directory: Path, round_id: str, key: str, policy: RsiStudyPolicy) -> bool:
    if policy.live is None or policy.live.campaign is None:
        return True
    receipt = directory / 'rounds' / round_id / 'campaign-admission.json'
    return receipt.exists() and read_record(receipt)['job'] == key and selected_job(directory, round_id, policy) == key


def architecture_references(directory: Path, policy: RsiStudyPolicy) -> dict[str, str]:
    """Publish stable names from this study's admission records and incumbent history."""
    references = {'incumbent': incumbent(directory, policy), 'baseline': policy.baseline}
    carried = _inherited_history(directory, policy)
    if carried:
        references.update({f"candidate:{cycle['round']}": cycle['candidate']
                           for cycle in carried['campaign']['cycles']
                           if cycle.get('candidate') in carried['comparators']})
    for job in sorted(directory.glob(f'{RSI_IMPLEMENTATION}-*')):
        result = job / 'result.json'
        round_id, _ = job_round(job.name, policy)
        if (not result.is_file() or not (directory / 'rounds' / round_id / 'plan.json').is_file()
                or not _campaign_admitted(directory, round_id, job.name, policy)):
            continue
        data = read_record(result)['implementation']
        if data is None:
            continue
        admission = ImplementationAdmission.model_validate(data)
        if admission.disposition == 'passed' and admission.trusted_tests is not None:
            references[f'candidate:{TypeAdapter(Key).validate_python(round_id)}'] = admission.candidate
    return references


def verified_architecture_reference(root: Path, directory: Path, owner: StudyPlan, reference: str) -> str | None:
    policy = owner.spec.rsi_study
    assert policy is not None
    if reference == 'incumbent':
        return incumbent(directory, policy)
    if reference == 'baseline':
        return policy.baseline
    round_id = TypeAdapter(Key).validate_python(reference.removeprefix('candidate:'))
    carried = _inherited_history(directory, policy)
    if carried:
        for cycle in carried['campaign']['cycles']:
            if cycle['round'] == round_id and cycle.get('candidate') in carried['comparators']:
                return cycle['candidate']
    key = selected_job(directory, round_id, policy)
    if (not (directory / key / 'result.json').is_file() or not (directory / 'rounds' / round_id / 'plan.json').is_file()
            or not _campaign_admitted(directory, round_id, key, policy)):
        return None
    seal = verify_implementation(root, directory, owner, key=key).implementation
    return seal.candidate if seal and seal.disposition == 'passed' and seal.trusted_tests is not None else None


def baseline_runtime(policy: RsiStudyPolicy) -> Admission:
    runtime = Admission(candidate=policy.baseline, parent=None, tree=policy.baseline_tree, image=policy.image)
    _verify_runtime(policy.repository, runtime)
    return runtime


def _verify_runtime(repository: Path, runtime: Admission) -> None:
    parents = git(repository, 'rev-list', '--parents', '-n', '1', runtime.candidate).decode().split()
    expected = [runtime.candidate, runtime.parent] if runtime.parent else [runtime.candidate]
    tree = git(repository, 'rev-parse', f'{runtime.candidate}^{{tree}}').decode().strip()
    if parents != expected or tree != runtime.tree:
        raise JournalIntegrityError('The runtime differs from the exact admitted Git object')


def round_lineage(root: Path, directory: Path, owner: StudyPlan, plan: RoundPlan) -> dict:
    assert plan.intervention is not None and owner.spec.rsi_study is not None
    policy = owner.spec.rsi_study
    current = incumbent(directory, policy)
    parent = plan.intervention.parent or current
    others = plan.intervention.additional_ancestry
    if parent in others or len(set(others)) != len(others):
        raise ValueError('Additional ancestry must name distinct admitted designs besides the Git parent')
    for candidate in (parent, *others):
        research_runtime(root, directory, owner, candidate)
    compare = current if plan.intervention.comparator == 'incumbent' else parent
    return {'incumbent': current, 'parent': parent, 'comparator': compare, 'additional_ancestry': list(others)}


def admitted_runtime(root: Path, directory: Path, owner: StudyPlan, candidate: str) -> Admission:
    policy = owner.spec.rsi_study
    assert policy is not None
    if candidate == policy.baseline:
        return baseline_runtime(policy)
    from .rsi_open_cycle import inherited_comparator

    carried = inherited_comparator(root, owner, candidate)
    if carried:
        target = Admission.model_validate(carried['runtime'])
        _verify_runtime(policy.repository, target)
        return target
    for job in sorted(directory.glob(f'{RSI_IMPLEMENTATION}-*')):
        path = job / 'result.json'
        if not path.exists():
            continue
        round_id, _ = job_round(job.name, policy)
        if not _campaign_admitted(directory, round_id, job.name, policy):
            continue
        implementation = read_record(path)['implementation']
        if not implementation or implementation['candidate'] != candidate:
            continue
        seal = verify_implementation(root, directory, owner, key=job.name).implementation
        assert seal is not None
        if seal.disposition != 'passed' or seal.trusted_tests is None:
            break
        if policy.live and policy.live.campaign:
            from .rsi_campaign_review import require_campaign_review

            require_campaign_review(root, directory / 'rounds' / round_id, owner, seal)
        target = Admission.model_validate(read_record(job / 'trusted-tests.json')['target'])
        _verify_runtime(policy.repository, target)
        return target
    raise ValueError('Choose an independently admitted parent from this study')


def uses_measured_research_parents(policy: RsiStudyPolicy) -> bool:
    campaign = policy.live.campaign if policy.live else None
    return bool(campaign and campaign.research_parent_policy == 'measured-development-v1')


def research_runtime(root: Path, directory: Path, owner: StudyPlan, candidate: str) -> Admission:
    """Resolve an exact measured development architecture for further research."""
    policy = owner.spec.rsi_study
    assert policy is not None
    if not uses_measured_research_parents(policy) or candidate == policy.baseline:
        return admitted_runtime(root, directory, owner, candidate)
    from .rsi_live_fixed import verified_comparator

    assert policy.fixed_snapshot is not None
    for completed in sorted(directory.glob('campaign/*/result.json')):
        cycle = read_record(completed)
        if (cycle.get('candidate') != candidate or cycle.get('state') != 'evaluated'
                or cycle.get('measurement_classification') != 'exploratory'):
            continue
        round_id = TypeAdapter(Key).validate_python(cycle['round'])
        path = directory / 'rounds' / round_id
        if not (path / 'result.json').is_file():
            raise JournalIntegrityError('Exploratory parent has no sealed round measurement')
        result = read_record(path / 'result.json')
        receipt = read_record(path / 'campaign-measurement.json')
        job = selected_job(directory, round_id, policy)
        if (result['candidate'] != candidate or receipt['cycle'] != int(completed.parent.name)
                or result.get('measurement_classification') != 'awaiting_fidelity_review'):
            raise JournalIntegrityError('Exploratory parent differs from the completed campaign measurement')
        seal = verify_implementation(root, directory, owner, key=job).implementation
        if seal is None or seal.candidate != candidate:
            raise JournalIntegrityError('Measured parent differs from the verified implementation')
        runtime = measurement_runtime(directory, round_id, policy, seal)
        report = verified_comparator(root, policy.fixed_snapshot, runtime)
        if report['run_id'] != result['treatment']:
            raise JournalIntegrityError('Measured parent differs from its settled canonical Evaluation')
        return runtime
    return admitted_runtime(root, directory, owner, candidate)


def measurement_runtime(directory: Path, round_id: str, policy: RsiStudyPolicy,
                        seal: ImplementationAdmission) -> Admission:
    receipt = directory / 'rounds' / round_id / 'campaign-measurement.json'
    job = selected_job(directory, round_id, policy)
    if (receipt.is_symlink() or not receipt.is_file() or read_record(receipt)['admission'] != seal.commitment
            or not policy.live or not policy.live.allows_measurement(seal)):
        raise JournalIntegrityError('Measurement requires the exact safe implementation and trusted diagnostics')
    runtime = Admission.model_validate(read_record(directory / job / 'trusted-tests.json')['target'])
    if (runtime.candidate, runtime.parent, runtime.tree, runtime.image) != (
            seal.candidate, seal.parent, seal.tree, policy.image):
        raise JournalIntegrityError('Measurement runtime differs from its deterministic admission')
    _verify_runtime(policy.repository, runtime)
    return runtime


def implementation_diagnostics(receipt_path: Path, seal: ImplementationAdmission, *,
                               recheck_digest: str | None = None) -> dict:
    """Give reviewers test outcomes without disclosing protected fixture inputs."""
    from private_client_graph.rsi.test_authority import ApplicationRegression, IndependentAcceptance, TrustedTestReceipt

    document = read_record(receipt_path)
    if value_digest(document) != (recheck_digest or seal.trusted_tests):
        raise JournalIntegrityError('Review diagnostics differ from the sealed implementation')
    receipt = TrustedTestReceipt.model_validate(document)
    application, acceptance = receipt.application, receipt.acceptance
    return {
        'development': seal.development_disposition,
        'protected_regression': (
            {'exit_code': application.exit_code, 'passed_tests': application.passed_tests}
            if isinstance(application, ApplicationRegression) else {'unavailable': application.error}),
        'protected_acceptance': (
            {'passed': sum(acceptance.scenarios.values()), 'total': len(acceptance.scenarios)}
            if isinstance(acceptance, IndependentAcceptance) else {'unavailable': acceptance.error}),
    }


def prepare_implementation(directory: Path, policy: RsiStudyPolicy, plan: RoundPlan,
                           transport: ImplementationTransport, *, recovery: bool = False) -> str:
    intervention = plan.intervention
    assert intervention is not None
    round_dir = directory / 'rounds' / plan.round_id
    lineage = read_record(round_dir / 'lineage.json')
    key = job_key(plan.round_id, recovery=recovery)
    path = directory / key / 'grant.json'
    if not path.exists():
        parent = lineage['parent']
        tree = git(policy.repository, 'rev-parse', f'{parent}^{{tree}}').decode().strip()
        if policy.live is not None:
            authority = live_acceptance(policy)
        else:
            if transport.acceptance is None:
                raise ValueError('The independent intervention acceptance compiler is unavailable')
            authority = TestAuthority(baseline=policy.baseline, baseline_tree=policy.baseline_tree,
                                      regression_tests=policy.regression_tests,
                                      acceptance=transport.acceptance(intervention))
        retry = policy.live.retry_untested_round if policy.live else None
        request = ImplementationRequest(parent=parent, intervention=intervention.specification,
            allowed_paths=retry.allowed_paths if retry else (),
            application_test_edits=policy.allows_application_test_edits,
            acceptance=intervention.acceptance, model=policy.implementation_model,
            resources=CodingResources(seconds=policy.implementation_seconds, substituted_calls=0),
            harness=policy.coding_harness, research_mode=policy.research_mode,
            research_feedback=bool(policy.live and policy.live.campaign and policy.live.campaign.research_feedback),
            expanded_context=policy.collaboration is not None,
            coding_profile=policy.coding_profile,
            coding_request_limit=policy.implementation_attempts if policy.coding_profile in OWNER_LIMITED_PROFILES else None,
            recovery_feedback=read_record(round_dir / 'coding-recovery.json')['feedback'] if recovery else None,
            edit_scope='sourced_prompt_append' if policy.live and policy.live.confirmed_execution else None)
        grant = RsiImplementationGrant(repository=policy.repository, parent_tree=tree, image=policy.image,
            request=request, attempts=policy.implementation_attempts, test_authority=authority)
        put_record(path, grant.model_dump(mode='json'))
    verify_intervention_grant(path, policy, plan, lineage)
    return key


def verify_intervention_grant(path: Path, policy: RsiStudyPolicy, plan: RoundPlan, lineage: dict) -> None:
    intervention = plan.intervention
    assert intervention is not None
    grant = RsiImplementationGrant.model_validate(read_record(path))
    authority = grant.test_authority
    _, recovery = job_round(path.parent.name, policy)
    feedback = read_record(path.parent.parent / 'rounds' / plan.round_id / 'coding-recovery.json')['feedback'] if recovery else None
    retry = policy.live.retry_untested_round if policy.live else None
    allowed_paths = retry.allowed_paths if retry else ()
    edit_scope = 'sourced_prompt_append' if policy.live and policy.live.confirmed_execution else None
    if (grant.repository != policy.repository or grant.image != policy.image
            or grant.attempts != policy.implementation_attempts
            or grant.request.parent != lineage['parent'] or grant.request.intervention != intervention.specification
            or grant.request.acceptance != intervention.acceptance
            or grant.request.resources.seconds != policy.implementation_seconds
            or grant.request.coding_profile != policy.coding_profile or grant.request.harness != policy.coding_harness
            or grant.request.model != policy.implementation_model or grant.request.research_mode != policy.research_mode
            or grant.request.expanded_context != (policy.collaboration is not None) or grant.request.investigation
            or grant.request.allowed_paths != allowed_paths or grant.request.edit_scope != edit_scope
            or grant.request.application_test_edits != policy.allows_application_test_edits
            or grant.request.recovery_feedback != feedback
            or grant.request.research_feedback != bool(policy.live and policy.live.campaign and policy.live.campaign.research_feedback)
            or authority is None or authority.baseline != policy.baseline
            or authority.baseline_tree != policy.baseline_tree or authority.regression_tests != policy.regression_tests
            or authority.acceptance == 'retry_pilot'
            or (policy.live is not None and authority != live_acceptance(policy))):
        raise JournalIntegrityError('Implementation authority differs from the round and standing policy')


def publish_arm(root: Path, receipts: Path, pair: ProtectedPair, snapshot: Snapshot,
                runtime: Admission, policy: RsiStudyPolicy, transport: GraphTransport, *,
                seconds: int, owner_reference: str | None = None) -> str:
    if not policy.fixture:
        raise ValueError('Protected RSI graph transport currently requires a provider-free fixture grant')
    _verify_runtime(policy.repository, runtime)
    deadline = monotonic() + seconds
    observations = {}
    for case in load_cases(root, snapshot):
        path = receipts / f'{case.case_id}.json'
        sources = list(case.reference.sources)
        if path.exists():
            observation = Observation.model_validate(read_record(path))
        else:
            if monotonic() >= deadline:
                raise ValueError('The protected graph arm exceeded its execution window')
            observation = execute(policy.repository, runtime, sources, transport.model,
                                  policy.graph_calls_per_case, deadline, transport.completion)
            put_record(path, observation.model_dump(mode='json'))
        observations[case.case_id] = observation
    publication = GraphPublication(admission=runtime_digest(runtime), snapshot=snapshot.digest,
                                   pair=pair.digest, observations=observations)
    return publish_rsi_graph(root, publication, approved_digest=publication.digest, owner_reference=owner_reference)


def _inherited_history(directory: Path, policy: RsiStudyPolicy) -> dict | None:
    campaign = policy.live.campaign if policy.live else None
    if campaign is None or campaign.open_cycle_continuation is None:
        return None
    from .rsi_open_cycle import inherited

    return inherited(directory, open_grant(campaign.root)[0])


def incumbent(directory: Path, policy: RsiStudyPolicy) -> str:
    carried = _inherited_history(directory, policy)
    current = carried['campaign']['incumbent'] if carried else policy.baseline
    for path in sorted((directory / 'promotions').glob('*.json')):
        event = read_record(path)
        if event['from'] != current:
            raise JournalIntegrityError('Incumbent promotion lineage is discontinuous')
        current = event['to']
    return current


def promotion_disposition(policy: RsiStudyPolicy, result: dict, lineage: dict) -> str:
    if result['intervention_success'] != 'passed' or lineage['comparator'] != lineage['incumbent']:
        return 'ineligible'
    report = result['comparison']['right']
    requirements = policy.standing
    graph = report['graph_f1']
    evidence = report['evidence_adjusted_f1']
    unavailable = sum(case['outcome'] != 'scored' for case in report['cases'])
    if evidence is None or report['state'] != 'complete':
        return 'inconclusive'
    if graph < requirements.graph_f1 or evidence < requirements.evidence_adjusted_f1:
        return 'ineligible'
    return 'eligible' if unavailable <= requirements.maximum_unavailable else 'ineligible'


def promotion_event(round_id: str, result: dict, lineage: dict, seal: ImplementationAdmission, rationale: str) -> dict:
    return {'round_id': round_id, 'from': lineage['incumbent'], 'to': seal.candidate,
            'rationale': rationale, 'evidence': value_digest(result)}


def evaluate_arm(root: Path, directory: Path, pair: ProtectedPair, snapshot: Snapshot,
                 owner: StudyPlan, plan: RoundPlan, label: str, operation: str, *,
                 required: Budget, judge_bound: Budget, transport: GraphTransport,
                 judge: Judge, check_dispatch: Callable[[], None]) -> EvaluationResult:
    policy = owner.spec.rsi_study
    assert policy is not None
    check_dispatch()
    identity = precommit_rsi_pair(root, pair)
    runtime = pair.baseline if label == 'baseline' else pair.treatment
    publication = publish_arm(root, directory / 'observations' / label, pair, snapshot, runtime, policy, transport,
                              seconds=plan.run_seconds)
    request = EvaluationRequest(snapshot=snapshot.digest, design='extractor-v1', design_version=1,
                                execution_mode='live', max_usd=judge_bound.usd, task_cap=owner.spec.attempts,
                                seconds=plan.run_seconds, judge_calls=plan.judge_calls, protected_rsi_graph=publication)
    native = preflight_evaluation(root, request)
    comparison = None
    if label == 'treatment':
        baseline = read_record(directory / 'baseline-run.json')
        comparison = freeze_comparison(root, ComparisonPlan(
            incumbent=baseline['run_id'], candidate=native, intended_treatment=plan.hypothesis.contrast,
            comparison_kind='complete_architectures',
            permitted_differences=(ConfigurationChange(path='protected_rsi_graph',
                                                       before=baseline['publication'], after=publication),)))
    bound = Budget(attempts=native.run.max_calls, usd=native.maximum_usd)
    downstream = judge_bound if label == 'baseline' else Budget()
    protected = required + downstream
    authority = reserve_capacity(root, operation, native.digest, bound, protected=protected, kind='evaluation',
        protected_providers=owner.provider_capacity(reasoning=required, deepseek=downstream))
    run = submit_evaluation(root, native, request_key=operation, comparison=comparison, authority=authority)
    put_record(directory / f'{label}-run.json', {'run_id': run, 'operation': operation,
        'plan_digest': native.digest, 'usd_ceiling': str(request.max_usd), 'comparison': comparison,
        'pair': identity, 'publication': publication})
    check_dispatch()
    return continue_evaluation(root, run, judge=judge)

"""Admit owner-side RSI receipts through the Coordinator and native v5 Evaluation."""

from collections.abc import Callable
from pathlib import Path

from pydantic import TypeAdapter

from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v5.evaluation import (
    EvaluationRequest, cancel_evaluation, continue_evaluation, preflight_evaluation, submit_evaluation,
    verify_evaluation,
)
from private_client_graph.research.benchmark_v5.protected_rsi import (
    GraphPublication as NativeGraphPublication, publish_rsi_graph,
)
from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
from private_client_graph.research.benchmark_v5.storage import (
    JournalIntegrityError, locked, private_root, put_record, read_record,
)
from private_client_graph.research.provider import ModelRequest, ModelResponse
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.rsi.contracts import ImplementationRequest
from private_client_graph.rsi.git_store import _changes, git
from private_client_graph.rsi.profile_receipt import read_profile
from private_client_graph.rsi.registry import _sealed_attempt, read_admission

from .authority import Budget, StudyPlan, reserve_capacity, settle_capacity
from .rsi_contracts import (
    GraphAdmission, GraphPublication, ImplementationAdmission, ProvisioningAdmission, RsiAdmission, RsiAdmissionRequest,
    RsiPhase, RsiRecordedGrant,
)


def admit_recorded_rsi(root: Path, directory: Path, plan: StudyPlan, action: RsiAdmissionRequest, *,
                       protected: Budget, check_dispatch: Callable[[], None]) -> RsiAdmission:
    grant = plan.spec.rsi_recorded
    if grant is None or 'recorded_rsi_admission' not in plan.operations:
        raise ValueError('The owner grant does not authorize recorded RSI admission')
    job = directory / 'rsi-jobs' / action.phase
    with locked(directory / '.rsi-jobs.lock'):
        if (job / 'result.json').exists():
            return _verify_result(root, directory, plan, grant, action.phase)
        check_dispatch()
        pending = active_rsi_jobs(directory)
        if pending and pending[0]['id'] != action.phase:
            raise ValueError('Reconcile the active RSI admission first')
        if (job / 'cancel.json').exists() or (directory / 'terminal.json').exists():
            raise ValueError('This RSI admission can no longer be dispatched')
        evidence = _admission_inputs(directory, plan, grant, action.phase)
        predictions = _checked_predictions(root, evidence) if isinstance(evidence, GraphPublication) else None
        request = _job_request(plan, action)
        key = _operation_key(action.phase)
        reserve_capacity(root, key, request['commitment'], Budget(), protected=protected, kind='recorded_rsi')
        put_record(job / 'request.json', request)
        check_dispatch()
        result: RsiAdmission
        if isinstance(evidence, GraphPublication):
            assert predictions is not None
            result = _continue_graph(root, job, key, evidence, predictions)
            publish_rsi_graph(root, NativeGraphPublication.model_validate(evidence.model_dump(mode='json')),
                              approved_digest=grant.graph_receipt)
        else:
            result = evidence
        settle_capacity(root, key, Budget())
        put_record(job / 'result.json', result.model_dump(mode='json'))
        return result


def active_rsi_jobs(directory: Path) -> list[dict[str, str]]:
    return [{'kind': 'recorded_rsi', 'id': path.parent.name}
            for path in sorted((directory / 'rsi-jobs').glob('*/request.json'))
            if not any((path.parent / filename).exists() for filename in ('result.json', 'cancel.json'))]


def cancel_rsi_jobs(root: Path, directory: Path) -> None:
    with locked(directory / '.rsi-jobs.lock'):
        for child in active_rsi_jobs(directory):
            phase: RsiPhase = TypeAdapter(RsiPhase).validate_python(child['id'])
            job = directory / 'rsi-jobs' / phase
            run = job / 'run.json'
            if run.exists():
                cancel_evaluation(root, read_record(run)['run_id'])
            settle_capacity(root, _operation_key(phase), Budget())
            put_record(job / 'cancel.json', {'phase': phase})


def verify_rsi_jobs(root: Path, directory: Path, plan: StudyPlan) -> dict[str, dict]:
    grant = plan.spec.rsi_recorded
    paths = sorted((directory / 'rsi-jobs').glob('*/result.json'))
    if paths and grant is None:
        raise JournalIntegrityError('Recorded RSI results require the original owner grant')
    if grant is None:
        return {}
    return {path.parent.name: _verify_result(root, directory, plan, grant, TypeAdapter(RsiPhase).validate_python(
        path.parent.name)).model_dump(mode='json') for path in paths}


def _verify_result(root: Path, directory: Path, plan: StudyPlan, grant: RsiRecordedGrant,
                   phase: RsiPhase) -> RsiAdmission:
    job = directory / 'rsi-jobs' / phase
    _verify_settlement(directory, plan, phase, job)
    retained = read_record(job / 'result.json')
    evidence = _admission_inputs(directory, plan, grant, phase)
    expected: RsiAdmission
    if isinstance(evidence, GraphPublication):
        _checked_predictions(root, evidence)
        expected = _graph_admission(root, evidence, read_record(job / 'run.json')['run_id'])
    else:
        expected = evidence
    if expected.model_dump(mode='json') != retained:
        raise JournalIntegrityError('RSI job result differs from its owner-side receipts')
    return expected


def _job_request(plan: StudyPlan, action: RsiAdmissionRequest) -> dict[str, str]:
    return {'phase': action.phase, 'commitment': value_digest([plan.digest, action.model_dump(mode='json')])}


def _verify_settlement(directory: Path, plan: StudyPlan, phase: RsiPhase, job: Path) -> None:
    request = _job_request(plan, RsiAdmissionRequest(phase=phase))
    key = f'{_operation_key(phase)}.json'
    zero = Budget().model_dump(mode='json')
    hold = read_record(directory / 'capacity' / key)
    commitment = {'grant': plan.digest, 'digest': request['commitment'], 'kind': 'recorded_rsi', 'bound': zero}
    if (read_record(job / 'request.json') != request or any(hold.get(key) != value for key, value in commitment.items())
            or read_record(directory / 'settled' / key) != zero):
        raise JournalIntegrityError('RSI job request or settlement differs from its shared grant commitment')


def _admission_inputs(directory: Path, plan: StudyPlan, grant: RsiRecordedGrant, phase: RsiPhase
                      ) -> ImplementationAdmission | ProvisioningAdmission | GraphPublication:
    implementation = _implementation(grant)
    if phase == 'implementation':
        return implementation
    _require_admission(directory, plan, implementation)
    provisioned = _provisioned(grant, implementation)
    if phase == 'provisioning':
        return provisioned
    _require_admission(directory, plan, provisioned)
    publication = _graph_publication(grant)
    if publication.admission != provisioned.admission:
        raise ValueError('The graph publication differs from the admitted candidate runtime')
    return publication


def _implementation(grant: RsiRecordedGrant) -> ImplementationAdmission:
    attempt = grant.implementation_attempt
    result = _sealed_attempt(grant.repository, grant.implementation_receipts, attempt)
    directory = private_root(grant.implementation_receipts) / attempt
    request = ImplementationRequest.model_validate(read_record(directory / 'request.json'))
    payload = [request.model_dump(mode='json'), result.model_dump(mode='json')]
    if value_digest(payload) != grant.implementation:
        raise ValueError('The sealed implementation differs from the owner commitment')
    parents = git(grant.repository, 'rev-list', '--parents', '-n', '1', result.candidate).decode().split()
    if parents != [result.candidate, result.parent] or result.changed_files != _changes(
            grant.repository, result.parent, result.candidate):
        raise ValueError('The implementation receipt differs from the sealed Git change')
    parent = read_admission(grant.repository, grant.registry, result.parent)
    if (result.paid_calls or result.expenditure_usd != 0 or result.image != parent.image
            or not request.model.startswith('fixture/') or result.substituted_calls > request.resources.substituted_calls):
        raise ValueError('The implementation does not bind the admitted parent and recorded resource limits')
    tree = git(grant.repository, 'rev-parse', f'{result.candidate}^{{tree}}').decode().strip()
    return ImplementationAdmission(commitment=grant.implementation, candidate=result.candidate, parent=result.parent,
                                   tree=tree, disposition=result.disposition)


def _provisioned(grant: RsiRecordedGrant, implementation: ImplementationAdmission) -> ProvisioningAdmission:
    profile = read_profile(grant.publication)
    admitted = read_admission(grant.repository, grant.registry, implementation.candidate)
    if (implementation.disposition not in ('passed', 'tests_failed') or profile.digest != grant.profile
            or (profile.candidate_commit, profile.candidate_tree) != (admitted.candidate, admitted.tree)
            or admitted.implementation_attempt != grant.implementation_attempt
            or admitted.package_profile_sha256 != profile.digest or admitted.package_profile_test_sha256 is None):
        raise ValueError('Provisioning requires the verified profile and offline test admission for the sealed candidate')
    return ProvisioningAdmission(implementation=implementation.commitment, profile=profile.digest,
        admission=value_digest(admitted.model_dump(mode='json')), candidate=admitted.candidate,
        image=admitted.image, tests=admitted.package_profile_test_sha256)


def _graph_publication(grant: RsiRecordedGrant) -> GraphPublication:
    path = grant.graphs
    private_root(path.parent)
    if path.is_symlink() or not path.is_file():
        raise ValueError('Graph publication requires an owner-side regular file')
    publication = GraphPublication.model_validate(read_record(path))
    if value_digest(publication.model_dump(mode='json')) != grant.graph_receipt:
        raise ValueError('Graph publication differs from the owner commitment')
    return publication


def _evaluation_request(publication: GraphPublication) -> EvaluationRequest:
    return EvaluationRequest(snapshot=publication.snapshot)


def _continue_graph(root: Path, job: Path, key: str, publication: GraphPublication,
                    predictions: dict[str, SourcedExtractionResult]) -> GraphAdmission:
    native = preflight_evaluation(root, _evaluation_request(publication))
    identity = submit_evaluation(root, native, request_key=key)
    put_record(job / 'run.json', {'run_id': identity})
    provenance = _graph_provenance(publication)
    continue_evaluation(root, identity, lambda request: _recorded_response(request, predictions, provenance))
    return _graph_admission(root, publication, identity)


def _checked_predictions(root: Path, publication: GraphPublication) -> dict[str, SourcedExtractionResult]:
    snapshot = verify_snapshot(root, publication.snapshot)
    if snapshot.selection.purpose == 'untouched':
        raise ValueError('Recorded RSI admission is limited to development snapshots')
    cases = load_cases(root, snapshot)
    if set(publication.observations) != {case.case_id for case in cases}:
        raise ValueError('Graph publication must cover the exact frozen snapshot roster')
    predictions: dict[str, SourcedExtractionResult] = {}
    for case in cases:
        observation = publication.observations[case.case_id]
        sources = list(case.reference.sources)
        digest = value_digest([item.model_dump(mode='json') for item in sources])
        if (observation.sources_sha256 != digest or observation.paid_calls or observation.provider_attempts
                or observation.expenditure_usd != 0):
            raise ValueError('Graph receipt differs from the frozen Sources or recorded authority')
        if observation.outcome != 'scored' or observation.prediction is None:
            raise ValueError('Recorded RSI admission requires a delivered graph for every frozen Case')
        build_canonical_state(observation.prediction.relationships, sources=sources)
        if predictions.setdefault(digest, observation.prediction) != observation.prediction:
            raise ValueError('Identical Sources cannot carry conflicting recorded predictions')
    return predictions


def _recorded_response(request: ModelRequest, predictions: dict[str, SourcedExtractionResult],
                       provenance: dict[str, str]) -> ModelResponse:
    if request.stage != 'extraction' or request.sources is None:
        raise ValueError('Recorded RSI requires the native sourced extraction slot')
    digest = value_digest([item.model_dump(mode='json') for item in request.sources])
    return ModelResponse(payload=predictions[digest].model_dump(mode='json'), raw_response=provenance)


def _graph_admission(root: Path, publication: GraphPublication, identity: str) -> GraphAdmission:
    expected_identity = value_digest(['pcg-v5-run', _operation_key('graph')])[:32]
    if identity != expected_identity:
        raise JournalIntegrityError('Recorded RSI Evaluation differs from the native operation identity')
    result = verify_evaluation(root, identity)
    bundle = Bundle.open(root / identity)
    binding = read_record(bundle.path / 'v5-binding.json')
    if (not isinstance(bundle.plan, RunPlan) or result.state != 'complete' or result.snapshot != publication.snapshot
            or binding['request'] != _evaluation_request(publication).model_dump(mode='json')):
        raise ValueError('Native Evaluation does not match the recorded RSI evaluation commitment')
    provenance = _graph_provenance(publication)
    for slot, case in zip(bundle.plan.planned_slots, result.cases, strict=True):
        observation = publication.observations[case['case_id']]
        if case['outcome'] != 'scored' or slot.extraction_attempt_id is None or observation.prediction is None:
            raise JournalIntegrityError('Native Evaluation is missing an admitted RSI graph')
        receipt = bundle.attempt(slot.extraction_attempt_id)
        response = receipt.get('response', {}) if receipt else {}
        if (response.get('raw_response') != provenance
                or response.get('payload') != observation.prediction.model_dump(mode='json')):
            raise JournalIntegrityError('Native extraction receipt differs from the admitted RSI prediction')
    return GraphAdmission(admission=publication.admission, publication=provenance['rsi_publication'],
        run_id=identity, snapshot=result.snapshot, result=value_digest(result.model_dump(mode='json')))


def _graph_provenance(publication: GraphPublication) -> dict[str, str]:
    return {'rsi_admission': publication.admission, 'rsi_publication': value_digest(publication.model_dump(mode='json'))}


def _require_admission(directory: Path, plan: StudyPlan,
                       admission: ImplementationAdmission | ProvisioningAdmission) -> None:
    job = directory / 'rsi-jobs' / admission.phase
    path = job / 'result.json'
    if not path.exists():
        raise ValueError(f'Admit the RSI {admission.phase} before proceeding')
    _verify_settlement(directory, plan, admission.phase, job)
    if read_record(path) != admission.model_dump(mode='json'):
        raise JournalIntegrityError('An upstream RSI admission differs from its verified receipts')


def _operation_key(phase: RsiPhase) -> str:
    return f'rsi-recorded-{phase}'

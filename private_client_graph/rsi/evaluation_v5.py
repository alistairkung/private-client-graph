"""Adapt protected candidate receipts to Benchmark v5's recorded scoring path."""
import json
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from uuid import uuid4

from benchmark_v3.replay_evidence import _attached_evidence
from private_client_graph.graph import build_canonical_state
from private_client_graph.research.artifacts import Bundle, write_json_once
from private_client_graph.research.benchmark_v5.evaluation import _candidate_input
from private_client_graph.research.benchmark_v5.evidence import assessment_inputs, assessment_items
from private_client_graph.research.benchmark_v5.snapshot import load_cases, verify_snapshot
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.comparison import compare_reports
from private_client_graph.research.semantic_evidence.reporting import snapshot_exact_report

from .deepseek_relay import DeepSeekRelay
from .execution import Admission, Completion, EvaluationRequest, Observation, execute
from .git_store import git
from .implementation import private_root
from .registry import read_admission
from .live_authority import LiveLedger, Phase

BENCHMARK_REVISION = '5231a699eadcb94acc02a68538e2f1949635646a'
_ROOT = Path(__file__).resolve().parents[2]



@dataclass(frozen=True)
class LiveArm:
    relay: DeepSeekRelay
    phase: Phase

    @property
    def per_case(self) -> int:
        if self.phase == 'parent':
            return 1
        if self.phase == 'candidate':
            return 2
        raise ValueError('A coding grant cannot execute Evaluation')

def evaluate(repository: Path, registry: Path, custody: Path, artifacts: Path, request: EvaluationRequest,
             provider: Completion | None, *, owner_reference: str | None = None,
             live: LiveArm | None = None) -> str:
    _verify_evaluator_revision()
    admission = read_admission(repository, registry, request.candidate)
    snapshot = verify_snapshot(custody, request.snapshot, owner_reference=owner_reference)
    cases = load_cases(custody, snapshot)
    if live is None and provider is None or live is not None and provider is not None:
        raise ValueError('Select either substituted responses or a live arm')
    if live is not None:
        _authorize_arm(live, request, admission, cases)
    root = private_root(artifacts) / uuid4().hex
    root.mkdir(mode=0o700)
    plan = RunPlan(inputs=[_candidate_input(case) for case in cases], execution_mode='recorded', max_calls=0)
    manifest = {'schema_version': 4, 'plan': plan.model_dump(mode='json'), 'task_ledger': str(root),
                'execution': 'rsi-recorded-v1', 'evaluator_revision': BENCHMARK_REVISION,
                'request': request.model_dump(mode='json'), 'admission': admission.model_dump(mode='json'),
                'scope': value_digest(snapshot.roster), 'scoring': value_digest(snapshot.scoring)}
    if live is not None:
        manifest.update(live_plan=live.relay.ledger.plan.digest, live_phase=live.phase,
                        attempts_per_case=live.per_case)
    write_json_once(root / 'manifest.json', manifest)
    deadline = monotonic() + request.resources.seconds
    remaining = request.resources.substituted_calls
    for number, case in enumerate(cases):
        sources = list(case.reference.sources)
        if monotonic() >= deadline:
            observation = Observation(sources_sha256=value_digest([item.model_dump(mode='json') for item in sources]),
                                      outcome='uncertain', exchanges=())
        elif live is not None:
            observation = _execute_live(repository, admission, sources, request, live, deadline)
        else:
            assert provider is not None
            observation = execute(repository, admission, sources, request.model, remaining, deadline, provider)
        remaining -= sum(item.disposition != 'declined' for item in observation.exchanges)
        write_json_once(root / f'{number:05d}.json', observation.model_dump(mode='json'))

    report = _replay(root, manifest, snapshot, cases)
    write_json_once(root / 'report.json', report)
    return root.name



def _authorize_arm(live: LiveArm, request: EvaluationRequest, admission: Admission, cases) -> None:
    plan = live.relay.ledger.plan
    expected_parent = admission.parent is None and admission.candidate == plan.baseline
    expected_candidate = admission.parent == plan.baseline and admission.implementation_attempt is not None
    if ((live.phase == 'parent' and not expected_parent)
            or (live.phase == 'candidate' and not expected_candidate)
            or request.snapshot != plan.snapshot or admission.image != plan.image
            or tuple(case.case_id for case in cases) != plan.synthetic_cases
            or request.resources.substituted_calls or request.model != 'deepseek-flash'):
        raise ValueError('Evaluation arm differs from the authorized Cases, lineage or model')
    if (live.relay.ledger.root / 'stop.json').exists():
        raise ValueError('Live authority is closed')
    live.relay.ledger.begin(live.phase)


def _execute_live(repository, admission, sources, request, live: LiveArm, deadline) -> Observation:
    attempts = []

    def complete(body: dict) -> dict:
        response = live.relay.send(live.phase, body, deadline=deadline)
        attempts.append(response.attempt)
        return json.loads(response.payload)

    observation = execute(repository, admission, sources, request.model, live.per_case, deadline, complete)
    return observation.model_copy(update={
        'provider_attempts': tuple(attempts), 'paid_calls': len(attempts), 'expenditure_usd': None,
    })

def verify(repository: Path, registry: Path, custody: Path, artifacts: Path, run: str, *,
           owner_reference: str | None = None, live_ledger: LiveLedger | None = None) -> dict:
    _verify_evaluator_revision()
    if len(run) != 32 or any(char not in '0123456789abcdef' for char in run):
        raise ValueError('Expected an evaluation identity')
    root = private_root(artifacts) / run
    manifest = json.loads((root / 'manifest.json').read_bytes())
    if 'live_plan' in manifest:
        if live_ledger is None or live_ledger.plan.digest != manifest['live_plan']:
            raise ValueError('Replay requires the exact live authority bound to the manifest')
        live_ledger.verify_runtime()
    request = EvaluationRequest.model_validate(manifest['request'])
    admission = read_admission(repository, registry, request.candidate)
    snapshot = verify_snapshot(custody, request.snapshot, owner_reference=owner_reference)
    if (admission != Admission.model_validate(manifest['admission'])
            or manifest['scope'] != value_digest(snapshot.roster)
            or manifest['scoring'] != value_digest(snapshot.scoring)
            or manifest['evaluator_revision'] != BENCHMARK_REVISION):
        raise ValueError('Candidate admission, snapshot, or evaluator custody has changed')
    rebuilt = _replay(root, manifest, snapshot, load_cases(custody, snapshot))
    if value_digest(rebuilt) != value_digest(json.loads((root / 'report.json').read_bytes())):
        raise ValueError('Recorded report does not match protected replay')
    return rebuilt


def compare(parent: dict, candidate: dict, *, allow_profile_change: bool = False) -> dict:
    before, after = parent['admission'], candidate['admission']
    if (after['parent'] != before['candidate'] or parent['request']['model'] != candidate['request']['model']
            or parent['request']['resources'] != candidate['request']['resources']):
        raise ValueError('Parent, model and resource authority must match')
    live_plan = parent.get('live_plan')
    if live_plan != candidate.get('live_plan'):
        raise ValueError('Live comparison requires common spending and snapshot authority')
    parent_profile, candidate_profile = before.get('package_profile_sha256'), after.get('package_profile_sha256')
    changed_runtime = (before['image'], parent_profile) != (after['image'], candidate_profile)
    if changed_runtime and (live_plan or not allow_profile_change or not candidate_profile):
        raise ValueError('The changed runtime requires explicit approval of a recorded package-profile comparison')
    left, right = parent['assessment'], candidate['assessment']
    result = {'parent': before['candidate'], 'candidate': after['candidate'],
              'graph_f1_delta': right['graph_f1']['f1'] - left['graph_f1']['f1'],
              'evidence_comparison': compare_reports(left, right)}
    if changed_runtime:
        result['package_profiles'] = {
            'parent': {'image': before['image'], 'receipt_sha256': parent_profile},
            'candidate': {'image': after['image'], 'receipt_sha256': candidate_profile},
        }
    return result


def _verify_evaluator_revision() -> None:
    if git(_ROOT, 'rev-parse', 'HEAD').decode().strip() != BENCHMARK_REVISION:
        raise ValueError('Use the pinned Benchmark v5 evaluator revision')
    if git(_ROOT, 'status', '--porcelain', '--untracked-files=all', '--', 'private_client_graph',
           'benchmark_v3', 'pyproject.toml', 'uv.lock', ':(exclude)private_client_graph/rsi'):
        raise ValueError('The pinned evaluation and scoring code must be clean')


def _replay(root, manifest, snapshot, cases) -> dict:
    observations, rows, items = [], [], []
    request = EvaluationRequest.model_validate(manifest['request'])
    charged = 0
    live = 'live_plan' in manifest
    attempt_limit = manifest['attempts_per_case'] if live else request.resources.substituted_calls
    seen: set[str] = set()
    for number, case in enumerate(cases):
        observation = Observation.model_validate_json((root / f'{number:05d}.json').read_bytes())
        sources = list(case.reference.sources)
        if observation.sources_sha256 != value_digest([item.model_dump(mode='json') for item in sources]):
            raise ValueError('Candidate receipt differs from the frozen ordered Sources')
        calls = sum(item.disposition != 'declined' for item in observation.exchanges)
        charged += calls
        attempts = set(observation.provider_attempts)
        if live and (len(attempts) != observation.paid_calls
                     or seen.intersection(attempts)
                     or observation.paid_calls != sum(item.disposition == 'substituted' for item in observation.exchanges)):
            raise ValueError('Live receipt is missing distinct provider attempts')
        if live:
            seen.update(attempts)
        if ((calls if live else charged) > attempt_limit
                or any(item.request.get('model') != request.model or item.request.get('stream') is True
                       for item in observation.exchanges if item.disposition != 'declined')):
            raise ValueError('Receipt exceeded the frozen model authority')
        has_graph = observation.outcome == 'scored'
        if has_graph != (observation.prediction is not None):
            raise ValueError('Candidate prediction disagrees with the receipt outcome')
        state = (build_canonical_state(observation.prediction.relationships, sources=sources)
                 if observation.prediction is not None else None)
        actual = _attached_evidence(state) if state is not None else {}
        expected = set(case.reference.graph_edges)
        items.extend(assessment_items(case, actual, has_graph=has_graph))
        rows.append({'case_id': case.case_id, 'tp': len(expected & actual.keys()),
                     'fp': sorted(actual.keys() - expected), 'fn': sorted(expected - actual.keys()),
                     'outcome': observation.outcome})
        observations.append(value_digest(observation.model_dump(mode='json')))
    inputs = assessment_inputs(Bundle(root, manifest), snapshot, rows, items)
    if live:
        quality = inputs.evidence_quality.model_copy(update={'observation_origin': 'live'})
        inputs = inputs.model_copy(update={'evidence_quality': quality})
    return {'admission': manifest['admission'], 'request': manifest['request'],
            **({'live_plan': manifest['live_plan'], 'scoring_mode': 'exact',
                'provider_attempts': sorted(seen)} if live else {}),
            'manifest_sha256': inputs.extractor_manifest_sha256,
            'receipts_sha256': value_digest(observations),
            'assessment': snapshot_exact_report(inputs)}

"""Run and replay only the owner-approved Benchmark v4 retained architecture matrix."""
from argparse import ArgumentParser
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dotenv import dotenv_values
import httpx

from private_client_graph.research.artifacts import (
    checksum, dependency_versions, write_json_once,
)
from private_client_graph.research.benchmark_v4 import configured_custody, load_workload
from private_client_graph.research.evidence_stage import PAIR_EVIDENCE_CONTRACT, RELIABILITY_POLICY
from private_client_graph.research.live_accounting import initialize_task, read_task, task_state
from private_client_graph.research.semantic_evidence import assessment as engine
from private_client_graph.research.semantic_evidence.inputs import extract_inputs
from private_client_graph.research.semantic_evidence.judging import judge_prompt_for_commitment
from private_client_graph.research.semantic_evidence.reporting import report, project_sealed_pairs

from consolidate import CACHED_RATE, RATES, SLOT_CEILING, accounting, consolidated

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmark-v4-semantic-reliability'))
import replay_supplementary as archive  # noqa: E402

CUSTODY = Path('runs/benchmark-v4-architecture-baseline').resolve()
PACKET = CUSTODY / 'preapproval-v1/inventory-and-execution-matrix.json'
LIVE = CUSTODY / 'execution-v1'
OFFLINE_SEAL = CUSTODY / 'offline-dispatch-verification-v1.json'
PACKET_SHA = 'fdb4eae6ba5e272a41d97045b332b3101458534e794483e21c0436d74974f840'
MAX_CALLS = 232
MAX_USD = Decimal('7.34976')
APPROVAL = (
    f'Owner approval on 3 December 2026 HKT, Benchmark v4 architecture matrix {PACKET_SHA}; '
    '232 judge calls, USD 7.34976, zero upstream and zero retries.'
)
PRICING = engine.PRICING.model_copy(update={'cached_input_per_million': float(CACHED_RATE),
    'retrieved_at': '2026-12-03'})


@dataclass(frozen=True)
class Phase:
    template: engine.Plan
    frozen: dict

    @property
    def run_id(self) -> str:
        return self.template.inputs.extractor_run

    @property
    def fresh(self) -> tuple[str, ...]:
        return tuple(slot['comparison_id'] for slot in self.frozen['fresh_slots'])


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read(path: Path):
    return json.loads(path.read_text())


def prior_bank() -> dict[str, engine.ReusedJudgment]:
    replay = archive.replay()
    old = archive._checked(Path(archive.__file__).with_name('supplementary-plan.json'), archive.PACKET_SHA)
    task = read_task(archive.task_root(archive.ROOT))
    ledger = Path(task['ledger'])
    reservations = {path.stem: read(path) for path in (ledger / 'reservations').glob('*.json')}
    bank = {}
    for _, attempts in archive._phase_attempts(old, task, ledger, reservations):
        for _, identity, retained in attempts:
            require(identity not in bank, 'Historic donor attempt repeated')
            bank[identity] = retained
    require(len(bank) == replay['verified_receipts'] == 257, 'Historic donor inventory changed')
    return bank


def load_matrix(path: Path = PACKET) -> dict:
    value = archive._checked(path, PACKET_SHA)
    variant = value['judge_variants'][value['recommended_judge_variant']]
    require(value['approval_status'] == 'proposal_without_dispatch_authority'
            and value['evaluation_contract'] == PAIR_EVIDENCE_CONTRACT
            and value['evaluation_policy'] == RELIABILITY_POLICY
            and value['execution_constraints'] == {'max_retries': 0, 'max_upstream_attempts': 0,
                                                   'comparisons_per_call': 1}
            and value['judge_settings'] == engine.SETTINGS.model_dump(mode='json')
            and value['judge_endpoint'] == engine.BASE_URL
            and value['judge_envelopes'] == {'input': engine.MAX_INPUT_TOKENS, 'output': engine.MAX_OUTPUT_TOKENS}
            and value['peak_judge_rates_usd_per_million'] == {'uncached_input': 1.32, 'output': 3.96}
            and variant['maximum_new_attempts'] == MAX_CALLS
            and Decimal(variant['authorizable_uncached_peak_usd']) == MAX_USD
            and MAX_USD == SLOT_CEILING * MAX_CALLS, 'The selected inventory differs from the approved authority')
    return value


def preflight(matrix: dict, bank: Mapping[str, engine.ReusedJudgment]) -> list[Phase]:
    custody = configured_custody()
    if custody is None:
        raise ValueError('Verified Benchmark v4 custody is unavailable')
    workload = load_workload(custody)
    variant = matrix['judge_variants'][matrix['recommended_judge_variant']]
    prompt = judge_prompt_for_commitment(variant['prompt_sha256'])
    require(workload.roster.sha256 == matrix['roster_commitment'] and len(workload.inputs) == 35
            and len(workload.qualified) == 34, 'The committed Benchmark v4 roster changed')
    earlier: dict[str, tuple[str, str]] = {}
    phases = []
    used_donors = {}
    for row, frozen in zip(matrix['run_matrix'], variant['roles'], strict=True):
        directory = Path(row['custody']).resolve()
        inputs = extract_inputs(directory, workload)
        quality = inputs.evidence_quality
        require(directory.name == row['run_id'] == frozen['run_id'] == inputs.extractor_run
                and row['manifest_sha256'] == inputs.extractor_manifest_sha256
                and quality.scope_sha256 == matrix['roster_commitment']
                and quality.qualified_reference_sha256 == matrix['qualified_reference_commitment']
                and quality.scoring_sha256 == matrix['scorer_commitment']
                and quality.observation_origin == 'live'
                and quality.qualified_graph.model_dump(mode='json') == row['qualified_graph'],
                'A retained Run or its scoring commitment changed')
        template = engine.Plan(version=PAIR_EVIDENCE_CONTRACT, reliability_policy=RELIABILITY_POLICY,
            directory=str(directory), task_id='unadmitted', task_root='unadmitted', task_call_ceiling=MAX_CALLS,
            inputs=inputs, system_prompt=prompt, request_sha256={}, dependencies=dependency_versions(),
            settings=engine.SETTINGS, pricing=PRICING, max_usd=MAX_USD)
        requests = {item.id: engine._request_digest(template, item) for item in template.comparisons}
        template = template.model_copy(update={'request_sha256': requests})
        phase = Phase(template, frozen)
        _validate_phase(phase, bank, earlier, used_donors)
        earlier.update((identity, (phase.run_id, requests[identity])) for identity in phase.fresh)
        phases.append(phase)
    require(len({phase.run_id for phase in phases}) == len(phases) == 14 and len(earlier) == MAX_CALLS
            and list(used_donors.values()).count(True) == 223 and list(used_donors.values()).count(False) == 1,
            'The approved phase, donor or payable count changed')
    return phases


def _validate_phase(phase: Phase, bank: Mapping[str, engine.ReusedJudgment],
                    earlier: dict[str, tuple[str, str]], used_donors: dict[str, bool]) -> None:
    plan, frozen = phase.template, phase.frozen
    items = {item.id: item for item in plan.comparisons}
    deps = {entry['comparison_id']: entry for entry in frozen['dependencies']}
    require(archive.request_commitment(plan) == frozen['request_inventory_sha256']
            and len(items) == len(plan.eligible) == frozen['fitting_requests']
            and set(items) == (set(phase.fresh) | deps.keys())
            and len(phase.fresh) == len(set(phase.fresh)) == frozen['counts'].get('new', 0)
            and not set(phase.fresh).intersection(deps)
            and len(deps) == len(frozen['dependencies'])
            and tuple(identity for identity in items if identity in set(phase.fresh)) == phase.fresh,
            'A phase contains missing, repeated, reordered or unapproved comparisons')
    for slot in frozen['fresh_slots']:
        identity = slot['comparison_id']
        require(identity not in earlier and identity not in bank
                and plan.request_sha256[identity] == slot['request_sha256']
                and engine._input_envelope(plan.system_prompt, items[identity]) == slot['input_envelope'],
                'A fresh slot repeats an earlier attempt or changes the wire commitment')
    for identity, entry in deps.items():
        require(plan.request_sha256[identity] == entry['request_sha256'], 'A dependency wire commitment changed')
        if entry['disposition'] == 'reuse_earlier_phase_slot':
            require(earlier.get(identity) == (entry['origin_run'], entry['request_sha256']),
                    'A phase dependency has no earlier approved owner')
            continue
        retained = bank[identity]
        require((retained.origin_run, retained.origin_plan_sha256, retained.origin_receipt_sha256) ==
                (entry['origin_run'], entry['origin_plan_sha256'], entry['origin_receipt_sha256']),
                'An archived receipt differs from its approved provenance')
        item = items[identity]
        assert isinstance(item, engine.Comparison)
        valid = engine.reliable_judgment(plan, item, retained) is not None
        require(entry['disposition'] == ('retained_validated' if valid else 'retained_unresolved'),
                'An archived disposition changed')
        used_donors[identity] = valid


def _materialize(phase: Phase, root: Path, task: dict, bank: Mapping[str, engine.ReusedJudgment]) -> engine.Plan:
    plan = phase.template
    items = {item.id: item for item in plan.comparisons}
    reused, carried = {}, {}
    for entry in phase.frozen['dependencies']:
        identity = entry['comparison_id']
        retained = bank[identity]
        require(retained.origin_run == entry['origin_run'], 'A retained dependency changed its origin Run')
        item = items[identity]
        assert isinstance(item, engine.Comparison)
        valid = engine.reliable_judgment(plan, item, retained) is not None
        (reused if valid else carried)[identity] = retained
    plan = plan.model_copy(update={'directory': str(root / 'phases' / phase.run_id),
        'task_id': task['task_id'], 'task_root': task['root'], 'reused': reused, 'carried_failures': carried,
        'max_calls': len(phase.fresh), 'max_usd': max(1, len(phase.fresh)) * SLOT_CEILING})
    require(tuple(item.id for item in plan.payable) == phase.fresh, 'Materialization changes the approved allowlist')
    engine._validate_plan(plan)
    return plan


def _read_phase(phase: Phase, root: Path, task: dict) -> tuple[int, dict[str, engine.ReusedJudgment]]:
    directory = root / 'phases' / phase.run_id
    plan, digest, retained_task = engine.open_plan(directory)
    require(task == retained_task and plan.inputs == phase.template.inputs
            and plan.request_sha256 == phase.template.request_sha256
            and tuple(item.id for item in plan.payable) == phase.fresh,
            'An executed phase differs from the approved plan')
    snapshot = engine.reservation_snapshot(plan, digest, task)
    if snapshot.authorization:
        authority = engine._recorded_authority(task, plan, digest)
        require(authority is not None and authority['approval_reference'] == APPROVAL,
                'An executed phase differs from the owner approval')
    fresh = {}
    for item in plan.payable:
        receipt = engine.read_receipt(directory, plan, item, snapshot)
        if receipt is not None:
            fresh[item.id] = engine.ReusedJudgment(origin_run=phase.run_id, origin_plan_sha256=digest,
                origin_receipt_sha256=checksum((directory / 'receipts' / f'{item.id}.json').read_bytes()),
                receipt=receipt)
    return len(snapshot.ids), fresh


def _snapshot(matrix: dict, phases: list[Phase], root: Path, prior: Mapping[str, engine.ReusedJudgment],
              stop: str | None) -> dict:
    task = read_task(root / 'task')
    bank = dict(prior)
    reports, operations = {}, {}
    all_receipts = []
    reserved = 0
    for phase in phases:
        directory = root / 'phases' / phase.run_id
        if directory.is_dir():
            expected = _materialize(phase, root, task, bank)
            actual, _, _ = engine.open_plan(directory)
            require(actual == expected, 'Retained phase or dependency does not match the frozen proposal')
            count, fresh = _read_phase(phase, root, task)
            require(not bank.keys() & fresh.keys(), 'A paid receipt repeats a retained comparison')
            bank.update(fresh)
            reserved += count
            receipts = [result.receipt for result in fresh.values()]
            all_receipts.extend(receipts)
            reports[phase.run_id] = report(directory)
            operations[phase.run_id] = accounting(count, receipts)
        else:
            reports[phase.run_id] = project_sealed_pairs(phase.template, bank)
            operations[phase.run_id] = accounting(0, [])
    used = task_state(Path(task['ledger']))['used']
    require(reserved == used <= MAX_CALLS, 'Campaign reservations differ from its original task ledger')
    cost = accounting(reserved, all_receipts)
    require(Decimal(cost['bound_usd']) <= MAX_USD, 'Campaign usage exceeds the approved USD ceiling')
    if stop is None:
        require(used == len(all_receipts) == MAX_CALLS
                and all(row['state'] in ('complete', 'complete_with_failures') and not row['campaign_stop']
                        for row in reports.values()), 'The frozen campaign did not settle all approved phases')
    return consolidated(matrix, reports, operations, {
        **cost, 'maximum_attempts': MAX_CALLS, 'authorized_usd': str(MAX_USD), 'matrix_sha256': PACKET_SHA,
        'unique_reused_prior': 223, 'retained_unresolved_prior': 1, 'upstream_attempts': 0, 'automatic_retries': 0,
    }, stop=stop)


def run_campaign(root: Path, matrix: dict, phases: list[Phase], prior: Mapping[str, engine.ReusedJudgment], *,
                 key: str, client: httpx.Client | None = None) -> dict:
    root.mkdir(mode=0o700, exist_ok=False)
    (root / 'phases').mkdir(mode=0o700)
    (root / 'task').mkdir(mode=0o700)
    task = initialize_task(root / 'task', 'Benchmark v4 consolidated architecture judges')
    write_json_once(root / 'campaign-authority.json', {
        'approval': APPROVAL, 'matrix_sha256': PACKET_SHA, 'maximum_attempts': MAX_CALLS, 'maximum_usd': str(MAX_USD),
    })
    bank = dict(prior)
    stop = None
    for number, phase in enumerate(phases, 1):
        print(f'Phase {number}/14 {phase.run_id[:8]}: {len(phase.fresh)} frozen judge slots', flush=True)
        try:
            plan = _materialize(phase, root, task, bank)
            digest = engine._publish_plan(plan)
            engine.execute(Path(plan.directory), approved_digest=digest, approval_reference=APPROVAL,
                           verified_rates=RATES, api_key=key, http_client=client)
            count, fresh = _read_phase(phase, root, task)
            require(count == len(fresh) == len(phase.fresh) and not fresh.keys() & bank.keys(),
                    'The executed phase differs from the original allowlist')
            bank.update(fresh)
        except (Exception, KeyboardInterrupt) as error:
            reason = str(error) if isinstance(error, ValueError) else type(error).__name__
            stop = f'Phase {number}: {reason}'
            write_json_once(root / 'hard-stop.json', stop)
            print(stop, flush=True)
            break
    result = _snapshot(matrix, phases, root, prior, stop)
    target = root / 'consolidated-results.json'
    write_json_once(target, result)
    write_json_once(root / 'consolidated-results-sha256.json', checksum(target.read_bytes()))
    print(f"{result['state']}: {result['campaign']['reserved_attempts']} reserved", flush=True)
    return result


def _fixture_response(request: httpx.Request) -> httpx.Response:
    packet = json.loads(json.loads(request.content)['messages'][1]['content'])
    decisions = [
        {**pair, 'verdict': 'Uncertain', 'reason': 'Offline fixture.', 'material_differences': [],
         'occurrences': [{'id': row['id'], 'basis': 'insufficient', 'citations': []}
                         for row in packet['occurrences'][pair['quotation_id']]]}
        for pair in packet['pairs']
    ]
    exact = [{**pair, 'flags': []} for pair in packet['exact_context_pairs']]
    return httpx.Response(200, json={
        'id': 'offline-fixture', 'object': 'chat.completion', 'created': 1, 'model': engine.MODEL,
        'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {
            'role': 'assistant', 'content': json.dumps({'decisions': decisions, 'exact_context_reviews': exact})}}],
        'usage': {'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30,
                  'prompt_cache_hit_tokens': 5},
    })


def _expect_denial(fn, description: str) -> None:
    try:
        fn()
    except (KeyError, ValueError):
        return
    raise AssertionError(f'Guard admitted {description}')


def _verify_guard(matrix: dict, phases: list[Phase], prior: dict) -> dict:
    verified_code = code_sha256()
    observed = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal observed
        observed += 1
        if observed == 1:
            raise httpx.ConnectError('Offline isolated transport failure', request=request)
        if observed == 2:
            response = _fixture_response(request).json()
            response['choices'][0]['message']['content'] = '{}'
            return httpx.Response(200, json=response)
        return _fixture_response(request)

    with TemporaryDirectory() as temporary:
        temp = Path(temporary).resolve()
        altered = temp / 'altered.json'
        altered.write_bytes(PACKET.read_bytes() + b' ')
        _expect_denial(lambda: load_matrix(altered), 'altered approval packet')
        original = phases[0]
        extra = {**original.frozen, 'fresh_slots': [*original.frozen['fresh_slots'],
                 original.frozen['fresh_slots'][0]]}
        _expect_denial(lambda: _validate_phase(Phase(original.template, extra), prior, {}, {}), 'repeated slot')
        donor = original.frozen['dependencies'][0]['comparison_id']
        invalid_bank = {**prior, donor: prior[donor].model_copy(update={'origin_receipt_sha256': '0' * 64})}
        _expect_denial(lambda: _validate_phase(original, invalid_bank, {}, {}), 'changed donor receipt')
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            result = run_campaign(temp / 'success', matrix, phases, prior, key='offline-fixture', client=client)
        require(result['state'] == 'complete' and observed == MAX_CALLS
                and result['campaign']['unknown_usage'] == 1
                and any(warning['status'] == 'invalid_judgment' for row in result['rows']
                        for warning in row['semantic']['warnings']), 'A single ordinary failure stopped the fixture')

        denied = 0
        def systemic(request: httpx.Request) -> httpx.Response:
            nonlocal denied
            denied += 1
            raise httpx.ConnectError('Offline repeated transport failure', request=request)
        with httpx.Client(transport=httpx.MockTransport(systemic)) as client:
            failure = run_campaign(temp / 'fault', matrix, phases, prior, key='offline-fixture', client=client)
        require(denied == failure['campaign']['reserved_attempts'] == 3 and failure['state'] == 'incomplete',
                'Systemic transport failure did not hard-stop dispatch')

        from private_client_graph.workbench.architecture_baseline_api import read_architecture_baseline
        view = read_architecture_baseline(temp / 'success')
        require(len(view.rows) == 14 and read_architecture_baseline(temp / 'fault').state == 'incomplete',
                'Workbench did not expose the approved Run rows and interruption state')
    require(verified_code == code_sha256(), 'The evaluator or Workbench changed during offline verification')
    return {'matrix_sha256': PACKET_SHA, 'code_sha256': verified_code, 'provider_calls': 0,
            'mock_attempts': observed, 'systemic_stop_mock_attempts': denied, 'workbench_rows': 14}


def code_sha256() -> str:
    files = [Path(__file__), Path(__file__).with_name('consolidate.py'), Path('uv.lock'),
             Path('private_client_graph/research/provider.py'),
             Path('private_client_graph/research/live_accounting.py'),
             Path('private_client_graph/workbench/architecture_baseline_api.py'),
             Path('private_client_graph/workbench/benchmark_v4_api.py'),
             Path('web/research/app/App.tsx'), Path('web/research/app/Sidebar.tsx'),
             Path('web/research/app/WorkbenchNavigation.tsx'), Path('web/research/shared/contracts.ts'),
             Path('web/research/workspace/api.ts'), Path('web/research/workspace/ArchitectureBaseline.tsx'),
             Path('web/research/workspace/architecture-baseline.css'),
             *sorted(Path(engine.__file__).parent.glob('*.py'))]
    return checksum(''.join(checksum(path.read_bytes()) for path in files).encode())


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('verify-offline', 'run-approved', 'replay'))
    args = parser.parse_args()
    matrix = load_matrix()
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('Custody verification forbids networking')):
        prior = prior_bank()
        phases = preflight(matrix, prior)
        if args.mode == 'verify-offline':
            verification = _verify_guard(matrix, phases, prior)
            write_json_once(OFFLINE_SEAL, verification)
            return
        if args.mode == 'replay':
            authority = read(LIVE / 'campaign-authority.json')
            require(authority['approval'] == APPROVAL and authority['matrix_sha256'] == PACKET_SHA
                    and authority['maximum_attempts'] == MAX_CALLS and authority['maximum_usd'] == str(MAX_USD),
                    'Retained campaign authority changed')
            stop_path = LIVE / 'hard-stop.json'
            value = _snapshot(matrix, phases, LIVE, prior, read(stop_path) if stop_path.is_file() else None)
            target = LIVE / 'consolidated-results.json'
            require(read(target) == value and read(LIVE / 'consolidated-results-sha256.json') == checksum(target.read_bytes()),
                    'Replay differs from the sealed consolidated projection')
            print(json.dumps({'provider_calls': 0, 'reproduced': True, 'state': value['state'],
                              'campaign': value['campaign']}, indent=2))
            return
    require(not LIVE.exists(), 'The approved campaign already started. Automatic resumption is disabled.')
    seal = read(OFFLINE_SEAL)
    require(seal == {'matrix_sha256': PACKET_SHA, 'code_sha256': code_sha256(), 'provider_calls': 0,
                    'mock_attempts': MAX_CALLS, 'systemic_stop_mock_attempts': 3, 'workbench_rows': 14},
            'The exact dispatch implementation and Workbench have no offline verification')
    key = os.getenv('DEEPSEEK_API_KEY') or dotenv_values(Path('.env')).get('DEEPSEEK_API_KEY')
    require(bool(key and key.strip()), 'A DeepSeek credential is unavailable')
    result = run_campaign(LIVE, matrix, phases, prior, key=key or '')
    if result['state'] != 'complete':
        raise SystemExit(2)


if __name__ == '__main__':
    main()

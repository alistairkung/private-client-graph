"""Verify the completed supplementary campaign from its private custody, offline."""
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.live_accounting import read_task, task_state
from private_client_graph.research.semantic_evidence import assessment
from private_client_graph.research.semantic_evidence.comparison import compare_reports
from private_client_graph.research.semantic_evidence.execution_policy import FaultState
from private_client_graph.research.semantic_evidence.reporting import project_sealed_pairs
from private_client_graph.research.semantic_evidence.store import entry, task_root
from verify_supplementary import ids_sha256, request_commitment

ROOT = Path('runs/parallel-discovery-2026-11-30').resolve()
EXPERIMENT = ROOT / 'reports/evidence-completeness/full-matched-v4'
ORIGINAL = EXPERIMENT / 'supplementary-pair-v2'
V1 = ORIGINAL / 'recovery-continuation-v1'
V2 = V1 / 'a0-presentation-recovery-v1'
LIVE = V2 / 'fault-isolation-v3/execution'
PACKET_SHA = '85769c451f127973bdde1c77526d3c4640432c4e1fd062a782f0238b819540cd'
SUMMARY_SHA = '80256f02573bf536d894a182bc6be92a4c70476d98f0244114c9d46cb799bc40'
FIRST_PLAN_SHA = 'd9d2bcf021a38d5c184ff30c955e32f9aff35c5020881620cebe74f8c280587c'
HISTORICAL_STOPS = {
    ORIGINAL / 'execution-summary.json': '881159770324da04fb2d84823e3004a08d70358b95f3f75d3ae2774412f002d0',
    V1 / 'execution/continuation-execution-summary.json': '7465b22ea35561b10f6960e8819553031fb20a0ce26fe684956f006a6b129e3c',
    V2 / 'execution/continuation-v2-execution-summary.json': '9765121c376cd5cc2f03fdafae7d002e66de23c2e10142b4a98c69476b880f06',
}
MANIFESTS = {
    V1 / 'execution/phase-2': '2dba891b0309ecdef3fbc91f418373136e375665823d4a824e6b2a2010cb9326',
    V2 / 'execution/phase-3': 'bdb921ebbeacbba0bfb8ce0025446d2ba083eea733705a88094d7d97a5dfdb44',
    LIVE / 'phase-3': '85fb2f7cd14c296d9dc852827975e12eaf452fb29ba653f270d92a0964e43d7d',
    LIVE / 'phase-4': '5cce887c4fd91e332f32a7b59e65d48231fa129f51cefec429066ab0e88c25ea',
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _read(path):
    return json.loads(path.read_text())


def _checked(path, digest):
    content = path.read_bytes()
    _require(checksum(content) == digest, f'Archived artifact changed at {path.name}')
    return json.loads(content)


def _sealed_attempts(directory, plan, snapshot, origin_digest, ledger, rows):
    authority = snapshot.authorization
    _require(authority is not None, 'A paid phase has no retained authority')
    invocation = plan.ledger_root / 'external-invocations' / authority
    for item in plan.comparisons:
        if item.id not in snapshot.ids:
            continue
        receipt = assessment.read_receipt(directory, plan, item, snapshot)
        _require(receipt is not None, 'A paid slot has no sealed outcome')
        start = _read(invocation / 'attempts' / f'{item.id}.started.json')
        finished = _read(invocation / 'attempts' / f'{item.id}.finished.json')
        response = receipt.response
        _require(start == rows[f'{authority}-{item.id}']
                 and start['purpose'] == _read(ledger / 'authorizations' / f'{authority}.json')['purpose']
                 and finished['attempt_id'] == item.id and finished['authorization'] == authority
                 and finished['task_id'] == plan.task_id
                 and finished['usage'] == (response.usage.model_dump() if response else None)
                 and finished['returned_model'] == (response.returned_model if response else None),
                 'Archived accounting differs from the sealed receipt')
        yield start['created_at'], item.id, assessment.ReusedJudgment(
            origin_run=plan.inputs.extractor_run, origin_plan_sha256=origin_digest,
            origin_receipt_sha256=checksum((directory / 'receipts' / f'{item.id}.json').read_bytes()),
            receipt=receipt)


def _tranche(directory, plan, ledger, rows):
    record = _read(directory / 'authorization-binding.json')
    authority = record['authorization']
    ids = frozenset(row['attempt_id'] for row in rows.values() if row['authorization'] == authority)
    digest = MANIFESTS[directory]
    manifest = _checked(directory / 'dispatch-manifest.json', digest)
    published = plan.ledger_root / 'external-invocations' / authority / 'authorization.json'
    _require(record == _read(ledger / 'authorizations' / f'{authority}.json') == _read(published)
             and record['approval_reference'] == manifest['approval_reference']
             and record['task_cap'] == manifest['task_cap']
             and record['invocation_cap'] == len(manifest['payable_ids'])
             and ids <= manifest['payable_ids'].keys() and manifest['run_id'] == plan.inputs.extractor_run
             and all(plan.request_sha256[key] == value for key, value in manifest['payable_ids'].items()),
             'Archived authority or request inventory changed')
    return _sealed_attempts(directory, plan, assessment.ReservationSnapshot(authority, ids), digest, ledger, rows)


def _phase_attempts(packet, task, ledger, rows):
    locations = ((), (V1 / 'execution/phase-2',), (V2 / 'execution/phase-3', LIVE / 'phase-3'), (LIVE / 'phase-4',))
    for phase, tranches in zip(packet['phases'], locations, strict=True):
        run_id = phase['run_id']
        directory = entry(ROOT, run_id, supplementary=True)
        if not tranches:
            plan, digest, retained_task = assessment.open_plan(directory)
            _require(digest == FIRST_PLAN_SHA and task == retained_task, 'The first phase plan changed')
            snapshot = assessment.reservation_snapshot(plan, digest, task)
            attempts = list(_sealed_attempts(directory, plan, snapshot, digest, ledger, rows))
        else:
            plan = assessment.plan_retained_run(ROOT / run_id, directory,
                task_root=task_root(ROOT), task_call_ceiling=packet['proposed_task_call_ceiling'],
                max_usd=Decimal(packet['maximum_peak_usd']),
                historical_plan_sha256=phase['historical_semantic_plan_sha256'])
            attempts = [row for tranche in tranches for row in _tranche(tranche, plan, ledger, rows)]
        _require(plan.inputs.extractor_manifest_sha256 == phase['run_manifest_sha256']
                 and request_commitment(plan) == phase['request_commitments_sha256']
                 and ids_sha256(identity for _, identity, _ in attempts) == phase['new_ids_sha256'],
                 'Frozen phase request commitments changed')
        yield plan, sorted(attempts)


def _check_projection(report, archived):
    _require(report['score_bounds'] == archived['bounds'], 'A canonical score interval changed')
    outcomes = {row['id']: row['decisions'] for row in report['targets']}
    _require(outcomes == {row['id']: row['decisions'] for row in archived['report']['targets']},
             'A canonical scoring decision changed')
    warnings = {
        row['comparison_id']: row['status'] if row.get('recovery') else 'unresolved'
        for row in report['warnings']
    }
    _require(warnings == {row['id']: row['status'] for row in archived['warnings']},
             'A recovery or unresolved comparison changed')


def replay():
    packet = _checked(Path(__file__).with_name('supplementary-plan.json'), PACKET_SHA)
    archived = _checked(LIVE / 'continuation-v3-execution-summary.json', SUMMARY_SHA)
    for path, digest in HISTORICAL_STOPS.items():
        _checked(path, digest)
    _checked(EXPERIMENT / 'execution/fixed-verdicts.json', packet['frozen_progression_sha256'])
    task = read_task(task_root(ROOT))
    ledger = Path(task['ledger'])
    rows = {path.stem: _read(path) for path in (ledger / 'reservations').glob('*.json')}
    _require(task_state(ledger)['used'] == len(rows) == packet['proposed_task_call_ceiling'],
             'Supplementary task accounting changed')
    reports, receipts, counts = [], {}, []
    faults = FaultState()
    for number, (plan, fresh) in enumerate(_phase_attempts(packet, task, ledger, rows), 1):
        counts.append(len(fresh))
        for _, identity, retained in fresh:
            _require(identity not in receipts, 'A canonical replay key was already attempted')
            receipts[identity] = retained
            faults = faults.advance(assessment.dispatch_outcome(plan, retained.receipt))
            faults.require_dispatch()
        report = project_sealed_pairs(plan, receipts)
        score_file = (LIVE / f'phase-{number}-recovered-score-report.json' if number < 3
                      else LIVE / f'phase-{number}' / 'score-report.json')
        _check_projection(report, _read(score_file))
        reports.append(report)
    _require(counts == [131, 85, 18, 23] and len(receipts) == 257, 'Campaign inventory changed')

    deltas = {}
    for arm, (control, treatment) in enumerate(zip(reports[:2], reports[2:], strict=True), 1):
        compared = compare_reports(control, treatment)
        calculated = compared['paired_bounds']
        expected = archived['paired'][str(arm)]['matched_delta']
        _require(compared['comparable'] and all(
            (bounds['lower'], bounds['upper']) == (expected[key]['lower'], expected[key]['upper'])
            for key, bounds in calculated.items()), 'A canonical paired interval changed')
        deltas[str(arm)] = calculated
    recovery = Counter(
        row['status'] for report in reports for row in report['warnings'] if row['status'].startswith('recovered_'))
    return {
        'verified_receipts': sum(counts), 'attempts_by_phase': counts, 'paired_bounds': deltas,
        'warnings_by_phase': [len(report['warnings']) for report in reports],
        'recovered_warning_occurrences': dict(recovery), 'provider_calls': 0,
        'historical_progression_preserved': True,
        'archived_summary_sha256': SUMMARY_SHA,
    }


if __name__ == '__main__':
    with patch('socket.socket.connect', side_effect=AssertionError('Campaign replay forbids networking')):
        print(json.dumps(replay(), indent=2, allow_nan=False))

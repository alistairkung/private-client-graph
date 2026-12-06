"""Durable local task authority and invocation reservations for schema-3 research.

The registry is provisioned explicitly once, not when a bundle is created or an
index is rebuilt. Authorization records are the task's append-only cap history.
"""
from contextlib import contextmanager
from collections.abc import Mapping
from decimal import Decimal
import fcntl
import json
import re
from pathlib import Path
from typing import Any, Iterator, Literal, TYPE_CHECKING
from uuid import uuid4

from .artifacts import BudgetExceeded, checksum, utc_now, write_json_once
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, exceeds_provider_limits, flash_peak_pricing
from .provider import ModelRequest, TokenUsage, json_request_envelope, model_request_digest
from .retained_graph_plan import GraphModelAllowance, RetainedGraphPlan
from .retained_inputs import value_digest
from .run_plan import RunPlan

if TYPE_CHECKING:
    from .provider import ModelResponse
    from .artifacts import Bundle


def initialize_task(root: Path, label: str) -> dict:
    """Explicit operator action; never reset or replace an existing task."""
    root = root.resolve()
    if not label.strip() or len(label) > 120:
        raise ValueError('Provide a task label of 1–120 characters')
    if ((root / 'live-task.json').exists()
            or any((root / 'task-ledgers').glob('live-*'))
            or any(root.glob('*/authorizations/*.json'))):
        raise ValueError('A live task is already provisioned; retain its accounting')
    identity = f'live-{uuid4().hex}'
    ledger = root / 'task-ledgers' / identity
    record = {'version': 1, 'task_id': identity, 'label': label,
              'root': str(root), 'ledger': str(ledger), 'created_at': utc_now()}
    write_json_once(ledger / 'task.json', record)
    write_json_once(root / 'live-task.json', record)
    return record


def read_task(root: Path) -> dict:
    root = root.resolve()
    registry = root / 'live-task.json'
    if registry.is_symlink():
        raise ValueError('Live task registry cannot be relocated')
    task = json.loads(registry.read_text())
    ledger = root / 'task-ledgers' / task['task_id']
    if task['root'] != str(root) or task['ledger'] != str(ledger) or ledger.is_symlink():
        raise ValueError('Live task ledger relocation is unsafe')
    if json.loads((ledger / 'task.json').read_text()) != task:
        raise ValueError('Live task registry and ledger do not match')
    return task


@contextmanager
def task_lock(ledger: Path) -> Iterator[None]:
    # Opening the lock must not recreate a missing ledger.
    with (ledger / '.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def task_state(ledger: Path) -> dict:
    task = json.loads((ledger / 'task.json').read_text())
    if read_task(Path(task['root'])) != task:
        raise ValueError('Live task authority mismatch')
    approvals = [json.loads(p.read_text()) for p in (ledger / 'authorizations').glob('*.json')]
    reservations = list((ledger / 'reservations').glob('*.json'))
    _validate_retained_reservations(task, ledger)
    return {'task_id': task['task_id'], 'label': task['label'], 'used': len(reservations),
            'cap': max((a['task_cap'] for a in approvals), default=0)}


def _validate_retained_reservations(task: dict, ledger: Path) -> None:
    # Detect lost reservations even when the next experiment is a different bundle.
    for manifest in Path(task['root']).glob('*/manifest.json'):
        try:
            value = json.loads(manifest.read_text())
        except (ValueError, OSError):
            continue
        if not isinstance(value, dict):
            continue
        if value.get('plan', {}).get('task_id') != task['task_id']:
            continue
        for attempt in (manifest.parent / 'attempts').glob('*.started.json'):
            attempt_id = json.loads(attempt.read_text())['attempt_id']
            shared = ledger / 'reservations' / f"{value['experiment_id']}-{attempt_id}.json"
            if not shared.exists():
                raise ValueError('Task ledger is incomplete; restore before live execution')

    for invocation in Path(task['root']).glob('external-invocations/external-*'):
        for attempt in (invocation / 'attempts').glob('*.started.json'):
            attempt_id = json.loads(attempt.read_text())['attempt_id']
            shared = ledger / 'reservations' / f'{invocation.name}-{attempt_id}.json'
            if not shared.exists():
                raise ValueError('Task ledger is incomplete; restore before live execution')


def plan_digest(bundle: 'Bundle') -> str:
    return checksum((bundle.path / 'manifest.json').read_bytes()
                    + (bundle.path / 'execution-binding.json').read_bytes())


def validate_authorization(bundle: 'Bundle') -> dict:
    if not bundle.authorization_id:
        raise ValueError('Explicit invocation approval is required before live execution')
    return read_run_authorization(bundle, bundle.authorization_id)


def read_run_authorization(bundle: 'Bundle', invocation: str) -> dict:
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', invocation):
        raise ValueError('Invalid retained Run authorization identity')
    task = read_task(bundle.path.parent)
    if str(bundle.task_ledger) != task['ledger'] or bundle.plan.task_id != task['task_id']:
        raise ValueError('Live task identity mismatch')
    key = f'{bundle.path.name}-{invocation}'
    record = json.loads((bundle.task_ledger / 'authorizations' / f'{key}.json').read_text())
    if (record['plan_digest'] != plan_digest(bundle)
            or record['bundle_path'] != str(bundle.path.resolve())
            or record['invocation'] != invocation
            or record['task_id'] != bundle.plan.task_id):
        raise ValueError('Approval does not match this plan, task and invocation')
    if record != json.loads((bundle.path / 'authorizations' / f'{invocation}.json').read_text()):
        raise ValueError('Approval publication is incomplete')
    plan = bundle.plan
    if isinstance(plan, RunPlan) and plan.is_dense_reconciliation:
        from .dense_contracts import FrozenDenseRetrievalPlan
        from .dense_verification import replay_commitment

        if (not isinstance(plan.retrieval, FrozenDenseRetrievalPlan)
                or record.get('replay_gate_digest') != replay_commitment(bundle, plan.retrieval)):
            raise ValueError('Dense authorization lacks the exact independent roster replay commitment')
    if isinstance(plan, RunPlan) and plan.is_lexical_dense_reconciliation:
        from .lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
        from .lexical_dense_verification import replay_commitment as lexical_dense_replay_commitment

        if (not isinstance(plan.retrieval, FrozenLexicalDenseRetrievalPlan)
                or record.get('replay_gate_digest') != lexical_dense_replay_commitment(bundle, plan.retrieval)):
            raise ValueError('Lexical–dense authorization lacks the exact independent roster replay commitment')
    grant = benchmark_stage_grant(plan)
    if any(record.get(key) != value for key, value in grant.items()):
        raise ValueError('Approved graph or semantic ceiling differs from the frozen Run')
    if isinstance(plan, RetainedGraphPlan):
        _hybrid_phase_slots(plan, record)
    elif isinstance(plan, RunPlan) and plan.is_retrieved_reconciliation and not grant:
        if (record.get('invocation_cap') != plan.maximum_attempts
                or any(record.get(key) != value for key, value in reconciliation_grant(plan).items())):
            raise ValueError('Approved reconciliation attempt or dollar ceiling differs from the frozen Run')
    return record


def benchmark_stage_grant(plan: RunPlan | RetainedGraphPlan | object) -> dict[str, Any]:
    if not isinstance(plan, (RunPlan, RetainedGraphPlan)):
        return {}
    if isinstance(plan, RunPlan) and plan.evaluation_mode == 'exact_only':
        return {'invocation_cap': plan.maximum_attempts, 'evaluation_derivation': 'exact_only',
                'graph_attempt_cap': plan.maximum_attempts,
                'graph_usd_ceiling': str(flash_peak_pricing(plan.pricing).maximum_context_usd(
                    AGENT_INPUT_LIMIT, plan.graph_output_tokens, plan.maximum_attempts)),
                'graph_provider_context_tokens': AGENT_INPUT_LIMIT, 'graph_output_tokens': plan.graph_output_tokens,
                'judge_attempt_cap': 0, 'judge_usd_ceiling': '0'}
    stage = plan.evidence_stage
    if isinstance(plan, RunPlan) and plan.protected_rsi_graph is not None:
        assert stage is not None
        return {'invocation_cap': stage.judge_calls, 'evaluation_derivation': 'protected_rsi_fixture',
                'graph_attempt_cap': 0, 'graph_usd_ceiling': '0',
                'judge_attempt_cap': stage.judge_calls, 'judge_usd_ceiling': str(stage.judge_max_usd)}
    if stage is None or stage.derivation_version is None:
        return {}
    limit = plan.admission.output_tokens if isinstance(plan, RetainedGraphPlan) and plan.admission else (
        plan.graph_output_tokens if isinstance(plan, RunPlan) else AGENT_OUTPUT_LIMIT)
    return {'invocation_cap': plan.maximum_attempts + stage.judge_calls,
            'evaluation_derivation': stage.derivation_version,
            'graph_attempt_cap': plan.maximum_attempts,
            'graph_usd_ceiling': str(stage.graph_max_usd(plan.maximum_attempts, limit)),
            'graph_provider_context_tokens': stage.agent_input_tokens, 'graph_output_tokens': limit,
            'judge_attempt_cap': stage.judge_calls, 'judge_usd_ceiling': str(stage.judge_max_usd),
            'judge_provider_context_tokens': stage.judge_context_tokens, 'judge_output_tokens': stage.judge_output_tokens}


def require_graph_usage_within_approval(plan: RunPlan | RetainedGraphPlan, row: Mapping[str, Any]) -> None:
    stage = plan.evidence_stage
    has_contract = (stage is not None and stage.derivation_version is not None
                    or isinstance(plan, RunPlan) and plan.evaluation_mode == 'exact_only')
    if not has_contract or not row.get('response'):
        return
    usage = TokenUsage.model_validate(row['response']['usage'])
    output = plan.admission.output_tokens if isinstance(plan, RetainedGraphPlan) and plan.admission else (
        plan.graph_output_tokens if isinstance(plan, RunPlan) else AGENT_OUTPUT_LIMIT)
    if (exceeds_provider_limits(usage, AGENT_INPUT_LIMIT, output)
            or any(value is not None and value < 0
                   for value in (usage.input_tokens, usage.output_tokens, usage.cached_tokens))
            or (usage.input_tokens is not None and (usage.cached_tokens or 0) > usage.input_tokens)):
        raise BudgetExceeded('Reported graph usage exceeded or invalidated the approved provider limits')


def reconciliation_grant(plan: RunPlan) -> dict[str, str | int]:
    return {'reconciliation_usd_ceiling': str(plan.reconciliation_usd_ceiling),
            'provider_context_tokens': AGENT_INPUT_LIMIT, 'output_tokens': AGENT_OUTPUT_LIMIT}


def _hybrid_phase_slots(plan: RetainedGraphPlan, authority: dict) -> tuple[GraphModelAllowance, ...]:
    phase = authority.get('hybrid_phase')
    if phase == 'combined':
        if (not plan.evidence_stage or not plan.evidence_stage.derivation_version or plan.admission is None
                or authority['request'].get('hybrid_phase') is not None
                or authority['task_cap'] != plan.admission.remainder_task_cap
                or authority.get('hybrid_usd_ceiling') != str(plan.maximum_usd(plan.admission.slots))):
            raise ValueError('Combined authority differs from the retained graph plan')
        return plan.admission.slots
    if (plan.admission is None or phase not in ('canary', 'remainder')
            or authority.get('request', {}).get('hybrid_phase') != phase
            or authority['task_cap'] != plan.admission.task_cap(phase)):
        raise ValueError('Live authority does not grant the frozen Hybrid phase')
    slots = plan.phase_slots(phase)
    if (authority['invocation_cap'] != len(slots)
            or authority.get('hybrid_usd_ceiling') != str(plan.maximum_usd(slots))):
        raise ValueError('Hybrid authority differs from the frozen attempt or dollar ceiling')
    return slots


def _hybrid_slot(plan: RetainedGraphPlan, slots: tuple[GraphModelAllowance, ...], record: Mapping[str, Any]
                 ) -> GraphModelAllowance:
    slot = next((slot for slot in slots if slot.attempt_id == record['attempt_id']), None)
    if slot is None:
        raise ValueError('Attempt is outside the approved Hybrid phase')
    request = ModelRequest.model_validate(record['request'])
    commitment = record.get('commitment', {})
    condition = next(row for row in plan.conditions if row.id == slot.condition)
    step = next(step for step in condition.steps if step.id == slot.operation)
    digest = model_request_digest(request)
    if (request.stage != slot.operation or request.settings != plan.settings
            or commitment.get('projection') != condition.projection_digest or commitment.get('rule') != step.rule
            or commitment.get('request_digest') != digest or (step.request_digest and step.request_digest != digest)
            or set(commitment.get('predecessors', {})) != set(step.predecessors)):
        raise ValueError('Reservation differs from its Hybrid model request commitment')
    if json_request_envelope(request) > slot.request_envelope_bytes:
        raise BudgetExceeded('Hybrid request exceeds its frozen wire envelope')
    return slot


def verify_hybrid_reservations(bundle: 'Bundle', attempt_ids: set[str]) -> None:
    experiment = bundle.manifest['experiment_id']
    paths = (bundle.task_ledger / 'reservations').glob(f'{experiment}-*.json')
    retained = {path.stem.removeprefix(f'{experiment}-') for path in paths
                if is_graph_attempt(json.loads(path.read_text()))}
    if retained != attempt_ids:
        raise ValueError('Hybrid reservations differ from shared custody. Recover the Run before replay.')


def verify_retained_attempt(bundle: 'Bundle', attempt_id: str, attempt: Mapping[str, Any],
                            verified_invocations: set[str]) -> None:
    prefix = f'{bundle.path.name}-'
    authority = attempt.get('authorization', '')
    if not authority.startswith(prefix):
        raise ValueError('Retained attempt has no matching live authorization')
    invocation = authority.removeprefix(prefix)
    if invocation not in verified_invocations:
        read_run_authorization(bundle, invocation)
        verified_invocations.add(invocation)
    identity = bundle.manifest['experiment_id']
    ledger = bundle.task_ledger / 'reservations' / f'{identity}-{attempt_id}.json'
    started = bundle.path / 'attempts' / f'{attempt_id}.started.json'
    reservation = json.loads(ledger.read_text())
    if (reservation.get('attempt_id') != attempt_id or reservation.get('authorization') != authority
            or reservation.get('request') != attempt['request']
            or (started.exists() and json.loads(started.read_text()) != reservation)):
        raise ValueError('Retained attempt differs from the shared reservation')
    plan = bundle.plan
    if isinstance(plan, RetainedGraphPlan) and is_graph_attempt(dict(attempt)):
        grant = read_run_authorization(bundle, invocation)
        _hybrid_slot(plan, _hybrid_phase_slots(plan, grant), reservation)
        if attempt['status'] == 'completed':
            usage = TokenUsage.model_validate(attempt['response']['usage'])
            assert plan.admission is not None
            if exceeds_provider_limits(usage, plan.admission.provider_context_tokens, plan.admission.output_tokens):
                raise ValueError('Reported provider usage exceeds the frozen Hybrid allowance')


def recover_reservations(bundle: 'Bundle') -> None:
    """Expose task-first crash reservations as uncertain before continuation review."""
    with task_lock(bundle.task_ledger):
        task_state(bundle.task_ledger)
        prefix = bundle.manifest['experiment_id']
        for shared in (bundle.task_ledger / 'reservations').glob(f'{prefix}-*.json'):
            record = json.loads(shared.read_text())
            path = bundle.path / 'attempts' / f"{record['attempt_id']}.started.json"
            if not path.exists():
                write_json_once(path, record)


def reserve(bundle: 'Bundle', path: Path, record: dict) -> bool:
    return _reserve(bundle, [(path, record)])


def reserve_pair(bundle: 'Bundle', entries: list[tuple[Path, dict]]) -> bool:
    return _reserve(bundle, entries)


def _reserve(bundle: 'Bundle', entries: list[tuple[Path, dict]]) -> bool:
    """Enforce task and invocation bounds for the entire batch under one lock."""
    from .provider_funding import funds_for

    funds = funds_for(bundle.path.parent)
    with task_lock(bundle.task_ledger):
        authority = validate_authorization(bundle)
        reservations = bundle.task_ledger / 'reservations'
        prefix = bundle.manifest['experiment_id']
        for previous in bundle.attempts():
            if not (reservations / f"{prefix}-{previous['attempt_id']}.json").exists():
                raise ValueError('Task ledger is incomplete; restore before live execution')
        pending = [(path, reservations / f"{prefix}-{record['attempt_id']}.json", record)
                   for path, record in entries]
        recovered = False
        for path, shared, _ in pending:
            if shared.exists() and not path.exists():
                write_json_once(path, json.loads(shared.read_text()))
                recovered = True
        if recovered:
            return False
        for path, _, _ in pending:
            if path.exists():
                raise FileExistsError(path)
        batch_size = len(entries)
        maximum = bundle.plan.max_calls
        if 'evaluation_derivation' in authority:
            maximum = authority['invocation_cap']
        if bundle.attempt_count + batch_size > maximum:
            raise BudgetExceeded('Frozen matrix allowance exhausted')
        state = task_state(bundle.task_ledger)
        records = [json.loads(p.read_text()) for p in reservations.glob('*.json')]
        for _, _, record in pending:
            if record.get('request', {}).get('reliability_policy'):
                _require_fresh_evidence(records, {record['attempt_id'].removeprefix('evidence-')})
        invocation_used = sum(r['authorization'] == authority['authorization'] for r in records)
        if invocation_used + batch_size > authority['invocation_cap']:
            raise BudgetExceeded('Approved invocation allowance exhausted; explicit continuation required')
        if state['used'] + batch_size > authority['task_cap']:
            raise BudgetExceeded('Shared task allowance exhausted; new explicit approval required')
        graph_pending = [record for _, _, record in pending if is_graph_attempt(record)]
        if 'evaluation_derivation' in authority:
            _enforce_evaluation_grant(bundle, authority, records, pending)
        if isinstance(bundle.plan, RetainedGraphPlan):
            plan = bundle.plan
            slots = _hybrid_phase_slots(plan, authority)
            added = tuple(_hybrid_slot(plan, slots, record) for record in graph_pending)
            already_reserved = {r['attempt_id'] for r in records if r['authorization'].startswith(f'{bundle.path.name}-')}
            spent = tuple(slot for slot in slots if slot.attempt_id in already_reserved)
            if plan.maximum_usd(spent + added) > plan.maximum_usd(slots):
                raise BudgetExceeded('Frozen Hybrid phase dollar ceiling exhausted')
        elif isinstance(bundle.plan, RunPlan) and bundle.plan.is_retrieved_reconciliation:
            for record in graph_pending:
                _verify_reconciliation_slot(bundle.plan, record)
        from .rolling_funding import reserve_funding

        reserve_funding(bundle, authority, records, [record for _, _, record in pending])
        # Shared records spend the slots, even if publication or dispatch is interrupted.
        authorized = [(path, shared, {**record, 'authorization': authority['authorization']})
                      for path, shared, record in pending]
        if funds:
            if not isinstance(bundle.plan, RunPlan) or bundle.plan.evidence_stage is None:
                raise BudgetExceeded('Rolling funding requires an exact native graph and Evidence price envelope')
            requests = [(value_digest([record['authorization'], record['attempt_id'], record['request']]),
                         _wallet_run_amount(bundle.plan, record)) for _, _, record in authorized]
            holds = funds.reserve_batch('deepseek', requests, check=bundle.check_funding_dispatch)
            for (_, _, record), hold in zip(authorized, holds, strict=True):
                record['wallet_hold'] = hold.name
        for _, shared, record in authorized:
            write_json_once(shared, record)
        for path, _, record in authorized:
            write_json_once(path, record)
        return True


def _wallet_run_amount(plan: RunPlan, record: dict) -> Decimal:
    stage = plan.evidence_stage
    assert stage is not None
    if is_graph_attempt(record):
        return stage.graph_max_usd(1, plan.graph_output_tokens)
    if not stage.judge_calls:
        raise BudgetExceeded('The frozen Run has no allowance for this Evidence request')
    return stage.judge_max_usd / stage.judge_calls


def settle_wallet_run_attempt(bundle: 'Bundle', identity: str, response: 'ModelResponse') -> None:
    from .provider_funding import deepseek_tariff_charge, funds_for

    record = bundle.attempt(identity)
    if not record or 'wallet_hold' not in record:
        return
    funds = funds_for(bundle.path.parent)
    if funds is None or not isinstance(bundle.plan, RunPlan) or bundle.plan.evidence_stage is None:
        raise ValueError('A funded attempt requires its native wallet and stage commitment')
    stage = bundle.plan.evidence_stage
    inputs: int
    if is_graph_attempt(record):
        pricing, inputs, outputs = stage.agent_peak_pricing, stage.agent_input_tokens, bundle.plan.graph_output_tokens
    else:
        pricing, inputs, outputs = stage.pricing, stage.judge_input_tokens, stage.judge_output_tokens
    charge = deepseek_tariff_charge(response, pricing, input_limit=inputs, output_limit=outputs)
    if charge is not None:
        hold = funds.policy.directory / 'deepseek' / record['wallet_hold']
        funds.settle(hold, charge, evidence_sha256=value_digest(response.model_dump(mode='json')))


def _enforce_evaluation_grant(bundle: 'Bundle', grant: dict, records: list[dict],
                              pending: list[tuple[Path, Path, dict]]) -> None:
    from .semantic_evidence.assessment import verify_run_reservation

    if (isinstance(bundle.plan, RunPlan) and bundle.plan.protected_rsi_graph
            and (bundle.path / 'v5-rsi-capacity.json').is_file()):
        from .coordinator.authority import require_open_rsi_dispatch

        require_open_rsi_dispatch(bundle.path.parent)
    new = [record for _, _, record in pending]
    already = [row for row in records if row['authorization'] == grant['authorization']]
    graph_count = sum(is_graph_attempt(row) for row in [*already, *new])
    if (graph_count > grant['graph_attempt_cap']
            or len(already) + len(new) - graph_count > grant['judge_attempt_cap']):
        raise BudgetExceeded('The frozen graph or semantic stage allowance is exhausted')
    for row in new:
        if not is_graph_attempt(row):
            verify_run_reservation(bundle, row)


def _verify_reconciliation_slot(plan: RunPlan, record: Mapping[str, Any]) -> None:
    from .retrieval_run import attempt_commitment

    assert plan.retrieval is not None
    slot = next((slot for slot in plan.planned_slots
                 if slot.reconciliation_attempt_id == record['attempt_id']), None)
    if slot is None:
        raise ValueError('Attempt is outside the frozen reconciliation inventory')
    condition = plan.retrieval.conditions[slot.sample_id.removesuffix('_fresh_01')]
    commitment = attempt_commitment(condition)
    request = ModelRequest.model_validate(record['request'])
    if record.get('commitment') != commitment or model_request_digest(request) != commitment['request_digest']:
        raise ValueError('Reservation differs from the frozen reconciliation request')


def authorize_external_invocation(root: Path, *, purpose: str, task_cap: int,
                                  invocation_cap: int, approval_reference: str) -> dict:
    """Explicit operator approval for non-research calls using the same task ceiling.

    This records authorization; it cannot infer the human's permission. Application
    quotas are separate and must not replace this durable pre-dispatch accounting.
    """
    if not purpose.strip() or not approval_reference.strip() or not 0 < invocation_cap <= task_cap <= 10000:
        raise ValueError('External invocation requires purpose, approval and finite positive bounds')
    task = read_task(root)
    ledger = Path(task['ledger'])
    with task_lock(ledger):
        state = task_state(ledger)
        if state['used'] > task_cap:
            raise ValueError('Task cap cannot be below already reserved attempts')
        identity = f'external-{uuid4().hex}'
        record = dict(kind='external', authorization=identity, task_id=task['task_id'],
            purpose=purpose, task_cap=task_cap, invocation_cap=invocation_cap,
            approval_reference=approval_reference, created_at=utc_now())
        write_json_once(ledger / 'authorizations' / f'{identity}.json', record)
        write_json_once(Path(task['root']) / 'external-invocations' / identity / 'authorization.json', record)
        return record


def reserve_external_attempt(root: Path, *, authorization: str, attempt_id: str,
                             unique_evidence: bool = False, request_sha256: str | None = None) -> bool:
    """Reserve before application smoke dispatch; False forbids reissuing an attempt."""
    _validate_external_identity(authorization, attempt_id)
    if request_sha256 is not None and not re.fullmatch(r'[a-f0-9]{64}', request_sha256):
        raise ValueError('External request commitment must be a SHA-256 digest')
    task = read_task(root)
    ledger = Path(task['ledger'])
    with task_lock(ledger):
        state = task_state(ledger)
        authority = json.loads((ledger / 'authorizations' / f'{authorization}.json').read_text())
        invocation = Path(task['root']) / 'external-invocations' / authorization
        if authority != json.loads((invocation / 'authorization.json').read_text()) or authority['kind'] != 'external':
            raise ValueError('External authorization publication does not match task authority')
        if authority['task_id'] != task['task_id']:
            raise ValueError('External authorization task mismatch')
        shared = ledger / 'reservations' / f'{authorization}-{attempt_id}.json'
        local = invocation / 'attempts' / f'{attempt_id}.started.json'
        if shared.exists():
            retained = json.loads(shared.read_text())
            if retained.get('request_sha256') != request_sha256:
                raise ValueError('External attempt cannot change its request commitment')
            if not local.exists():
                write_json_once(local, retained)
            return False
        records = [json.loads(path.read_text()) for path in (ledger / 'reservations').glob('*.json')]
        if unique_evidence:
            _require_fresh_evidence(records, {attempt_id})
        if sum(record['authorization'] == authorization for record in records) >= authority['invocation_cap']:
            raise BudgetExceeded('External invocation allowance exhausted')
        if state['used'] >= authority['task_cap']:
            raise BudgetExceeded('Shared task allowance exhausted; new explicit approval required')
        record = dict(attempt_id=attempt_id, authorization=authorization, task_id=task['task_id'],
                      purpose=authority['purpose'], created_at=utc_now())
        if request_sha256 is not None:
            record['request_sha256'] = request_sha256
        write_json_once(shared, record)
        write_json_once(local, record)
        return True


def verify_fresh_evidence(ledger: Path, comparisons: set[str]) -> None:
    with task_lock(ledger):
        records = [json.loads(path.read_text()) for path in (ledger / 'reservations').glob('*.json')]
        _require_fresh_evidence(records, comparisons)


def _require_fresh_evidence(records: list[dict], comparisons: set[str]) -> None:
    from .evidence_stage import PAIR_EVIDENCE_CONTRACT

    if any((record.get('purpose', '').startswith(f'{PAIR_EVIDENCE_CONTRACT} ')
            and record['attempt_id'] in comparisons)
           or (record.get('request', {}).get('stage') == 'evidence_equivalence'
               and record['attempt_id'].removeprefix('evidence-') in comparisons) for record in records):
        raise ValueError('This pair comparison was previously reserved in the same task.')


def finish_external_attempt(root: Path, *, authorization: str, attempt_id: str,
                            outcome: Literal['completed', 'failed', 'uncertain'],
                            error_type: str | None = None, usage: TokenUsage | None = None,
                            returned_model: str | None = None,
                            artifact_sha256: str | None = None) -> None:
    """Retain an application outcome without refunding its reserved attempt.

    Exception types, rather than exception messages, avoid persisting transport
    credentials. Missing completions remain uncertain after a process crash.
    """
    _validate_external_identity(authorization, attempt_id)
    if outcome not in ('completed', 'failed', 'uncertain'):
        raise ValueError('Invalid external attempt outcome')
    task = read_task(root)
    ledger = Path(task['ledger'])
    with task_lock(ledger):
        task_state(ledger)
        invocation = Path(task['root']) / 'external-invocations' / authorization
        shared = ledger / 'reservations' / f'{authorization}-{attempt_id}.json'
        started = invocation / 'attempts' / f'{attempt_id}.started.json'
        reservation = json.loads(shared.read_text())
        if reservation != json.loads(started.read_text()):
            raise ValueError('External completion requires matching retained reservations')
        write_json_once(invocation / 'attempts' / f'{attempt_id}.finished.json', dict(
            attempt_id=attempt_id, authorization=authorization, task_id=task['task_id'],
            outcome=outcome, error_type=error_type,
            usage=usage.model_dump() if usage is not None else None,
            returned_model=returned_model, finished_at=utc_now(),
            **({'artifact_sha256': artifact_sha256} if artifact_sha256 else {})))


def _validate_external_identity(authorization: str, attempt_id: str) -> None:
    if (not re.fullmatch(r'external-[a-f0-9]{32}', authorization)
            or not re.fullmatch(r'[a-zA-Z0-9_-]+', attempt_id)):
        raise ValueError('Invalid external authorization or attempt identity')


def is_graph_attempt(row: dict) -> bool:
    return row.get('request', {}).get('stage') != 'evidence_equivalence'


def retained_run_attempts(bundle: 'Bundle', *, include_evidence: bool = False) -> tuple[list[dict], list[str]]:
    """Read shared-only reservations without invoking mutating crash recovery."""
    def is_in_scope(row: dict) -> bool:
        return include_evidence or is_graph_attempt(row)

    local = [row for row in bundle.attempts() if is_in_scope(row)]
    if bundle.plan.kind != 'live_experiment':
        return local, []
    if not bundle.task_ledger.is_dir():
        return local, ['Authoritative task ledger is unavailable; incurred attempts cannot be verified.']
    prefix = bundle.manifest['experiment_id']
    shared = [json.loads(path.read_text()) for path in
              sorted((bundle.task_ledger / 'reservations').glob(f'{prefix}-*.json'))]
    shared = [row for row in shared if is_in_scope(row)]
    shared_by_id = {row['attempt_id']: row for row in shared}
    missing = any(row['attempt_id'] not in shared_by_id for row in local)
    mismatched = include_evidence and any(
        any(row.get(key) != value for key, value in shared_by_id.get(row['attempt_id'], {}).items()
            if key != 'status')
        for row in local if not is_graph_attempt(row)
    )
    reasons = (['Authoritative task ledger is incomplete.'] if missing else [])
    if mismatched:
        reasons.append('Evidence attempt differs from its authoritative task reservation.')
    local_ids = {row['attempt_id'] for row in local}
    return [*local, *(row for row in shared if row['attempt_id'] not in local_ids)], (
        reasons)

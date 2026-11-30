"""Freeze the paired Reflector output-contract ablation through a mock transport."""
import argparse
import json
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from private_client_graph.extraction.reflector_exact_edge import reflection_prompt_for_version, reflection_schema_for_version

from .agent_designs import PARALLEL_DISCOVERY_REFLECTOR, get_agent_design
from .artifacts import Bundle, benchmark_v4_scoring_digest, checksum, write_json_once
from .benchmark_v4 import load_workload
from .benchmark_v4_discovery_origin import ReflectionOrigin, verify_discovery_origin
from .benchmark_v4_run import require_frozen_plan
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .live_accounting import plan_digest, read_task, retained_run_attempts, task_state
from .plan import Pricing
from .provider import ModelRequest
from .reconciliation_replay import reconciliation_input_envelope
from .reflection_replay import reflection_request
from .reflector_pilot import (
    PROVIDER_MODEL_VERSION, _CHAT_COMPLETIONS_URL, _CONTEXT_LIMIT, _capture_provider_body, _implementation_revision,
    _peak_attempt_cost,
)
from .retained_inputs import value_digest


_FULL_PLAN = 'reports/parallel-discovery-exact-edge-reflector-full-benchmark-v4-frozen-plans-75be6e9b.json'
_FULL_SHA = '8acc0810be00e04ee312f1d16b11b28892cd19fa77702359cffec61bae4e003f'
_PANEL = (
    ('N000', 1, 'Prior missing echo, with a records title liable to be mistaken for trustee office.'),
    ('A2', 2, 'Prior missing echoes and a cutoff separating an incumbent from a contingent replacement.'),
    ('C0', 2, 'Prior missing echo and a supported designation identified across two similarly named settlement packets.'),
    ('T000', 2, 'Prior missing citation and operative roles established by reading the deed and schedule together.'),
    ('L000', 1, 'Complementary support across civil registration, the sighting note and marriage confirmation.'),
)
_ARMS = (('exact-edge', 2), ('no-echo', 3))


def _capture(request: ModelRequest) -> tuple[dict, str, int, int]:
    body = _capture_provider_body(request)
    envelope = reconciliation_input_envelope(request)
    if envelope + AGENT_OUTPUT_LIMIT > min(_CONTEXT_LIMIT, AGENT_INPUT_LIMIT):
        raise ValueError('Pilot request exceeds the frozen context envelope')
    return json.loads(body), checksum(body), len(body), envelope


def _commit_arm(version: int) -> dict:
    schema = reflection_schema_for_version(version).model_json_schema()
    return {'reflection_version': version, 'prompt_sha256': checksum(reflection_prompt_for_version(version).encode()),
            'response_schema_sha256': value_digest(schema), 'response_schema': schema}


def freeze_no_echo_pilot(root: Path, custody: Path, task_root: Path, pricing: Pricing) -> dict:
    """Verify both historical origins and freeze two fresh paired requests per Condition."""
    revision = _implementation_revision()
    raw = (root / _FULL_PLAN).read_bytes()
    if checksum(raw) != _FULL_SHA:
        raise ValueError('Exact-Edge full benchmark commitment differs')
    previous = json.loads(raw)
    task = read_task(task_root)
    budget = task_state(Path(task['ledger']))
    if (budget['used'], budget['cap']) != (0, 0) or task['task_id'] == previous['existing_task_before']['task_id']:
        raise ValueError('This pilot requires its own unused and unauthorized task ledger')
    workload = load_workload(custody)
    if previous['benchmark_sha256'] != workload.roster.sha256:
        raise ValueError('Benchmark reference commitment differs')
    parent_origins = {}
    for entry in previous['runs']:
        bundle = Bundle.open(root / entry['run_id'])
        plan = require_frozen_plan(bundle, workload)
        origin = verify_discovery_origin(bundle, workload)
        if (plan.benchmark_design().label.version != 2 or not isinstance(origin, ReflectionOrigin)
                or plan_digest(bundle) != entry['plan_sha256']
                or origin.lineage.run_id != entry['parent_run_id']
                or origin.lineage.plan_digest != entry['parent_plan_sha256']):
            raise ValueError('Full Exact-Edge Run or parent commitment differs')
        retained_attempts, reasons = retained_run_attempts(bundle)
        if reasons:
            raise ValueError('Historical Exact-Edge receipts could not be verified')
        parent_origins[entry['order']] = (entry, origin, plan.settings, {row['attempt_id']: row for row in retained_attempts})

    design = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, version=2)
    settings = design.default_settings()
    peak_attempt_cost = _peak_attempt_cost(pricing, settings.model)
    arms = {arm: _commit_arm(version) for arm, version in _ARMS}
    if (arms['exact-edge']['prompt_sha256'] != dict(design.prompt_hashes)['reflection']
            or arms['exact-edge']['response_schema_sha256'] != design.response_schema_sha256):
        raise ValueError('Current Exact-Edge control differs from the frozen contract')
    conditions = []
    requests: list[dict] = []
    analyst = []
    for ordinal, (condition, parent_number, reason) in enumerate(_PANEL, start=1):
        entry, origin, frozen_settings, attempts = parent_origins[parent_number]
        if frozen_settings != settings:
            raise ValueError('Pilot model settings differ from the historical Exact-Edge settings')
        template_id = f'v4_{condition.lower()}'
        sample_id = f'{template_id}_fresh_01'
        packet = origin.packets[sample_id]
        lineage = origin.lineage.conditions[template_id]
        historical_attempt_id = f'{sample_id}-reflection'
        prior = entry['reflection_request_commitments'][historical_attempt_id]
        historical = attempts[historical_attempt_id]
        if historical['status'] != 'completed' or value_digest(historical['request']) != prior['model_request_sha256']:
            raise ValueError('Historical Exact-Edge receipt differs from the frozen control')
        packet_data = packet.model_dump(mode='json')
        if (set(packet_data) != {'sources', 'entities', 'relationships', 'evidence', 'workers'}
                or value_digest(packet_data) != lineage.packet_digest or lineage.parent_outcome != 'scored'
                or not lineage.parent_graph_digest or not all(lineage.receipt_digests.values())):
            raise ValueError('Pilot packet must contain only verified documentary inputs on a published graph')
        conditions.append({'condition': condition, 'sample_id': sample_id, 'parent_run_id': origin.lineage.run_id,
                           'parent_plan_sha256': origin.lineage.plan_digest,
                           'ordered_sources_sha256': lineage.source_digest, 'parent_graph_sha256': lineage.parent_graph_digest,
                           'packet_sha256': lineage.packet_digest, 'worker_receipt_sha256': lineage.receipt_digests,
                           'historical_exact_edge_run_id': entry['run_id'], 'historical_exact_edge_plan_sha256': entry['plan_sha256'],
                           'historical_exact_edge_receipt_sha256': value_digest(historical)})
        analyst.append({'condition': condition, 'parent_number': parent_number, 'selection_rationale': reason})
        paired = []
        for arm, version in (_ARMS if ordinal % 2 else reversed(_ARMS)):
            request = reflection_request(packet, settings, version=version)
            wire, sha, size, envelope = _capture(request)
            request_sha = value_digest(request.model_dump(mode='json'))
            if wire['messages'][0] != {'role': 'system', 'content': reflection_prompt_for_version(version)}:
                raise ValueError('Pilot wire prompt differs from its arm commitment')
            if arm == 'exact-edge' and (sha != prior['wire_sha256'] or size != prior['wire_bytes']
                                        or request_sha != prior['model_request_sha256'] or request_sha != lineage.request_digest):
                raise ValueError('Pilot control request must match the executed full-benchmark request')
            order = len(requests) + 1
            requests.append({'order': order, 'attempt_id': f'{order:02d}-{condition.lower()}-{arm}',
                             'condition': condition, 'arm': arm, 'model_request_sha256': request_sha,
                             'request_sha256': sha, 'request_bytes': size, 'input_bytes_plus_framing': envelope,
                             'request': wire})
            paired.append({**wire, 'messages': wire['messages'][1:]})
        if paired[0] != paired[1] or paired[0]['messages'] != [{'role': 'user', 'content': packet.model_dump_json()}]:
            raise ValueError('Paired requests must have identical model settings and documentary input')

    bound = len(requests) * peak_attempt_cost
    return {'contract': 'reflector-exact-edge-no-echo-matched-pilot-v1',
            'status': 'frozen_awaiting_separate_paid_approval', 'implementation': revision,
            'historical_exact_edge_full_plan_sha256': _FULL_SHA, 'benchmark_sha256': workload.roster.sha256,
            'scorer_sha256': benchmark_v4_scoring_digest(), 'task': task, 'task_before': budget,
            'endpoint': _CHAT_COMPLETIONS_URL, 'documented_provider_model_version': PROVIDER_MODEL_VERSION,
            'settings': settings.model_dump(mode='json'), 'arms': arms, 'conditions': conditions, 'requests': requests,
            'analyst_only': {'selection': analyst, 'comparison': 'Compare fresh paired replies on the selected development panel. '
                'Report schema and graph availability separately from pruning and rationale quality. Score against the '
                'unchanged reference only after publication and compare exact surviving Source–quotation Evidence.'},
            'maximum_attempts': len(requests), 'maximum_discovery_attempts': 0, 'maximum_assessment_attempts': 0,
            'maximum_retry_attempts': 0, 'paid_attempts_reserved': 0, 'pricing': pricing.model_dump(mode='json'),
            'context_token_limit': _CONTEXT_LIMIT, 'conservative_input_tokens_per_attempt': AGENT_INPUT_LIMIT,
            'maximum_output_tokens_per_attempt': AGENT_OUTPUT_LIMIT, 'estimated_worst_case_usd': str(bound),
            'proposed_usd_ceiling': str(bound.quantize(Decimal('0.01'), rounding=ROUND_CEILING)),
            'receipt_requirements': 'After approval, bind the plan hash, cap and spending ceiling to one external invocation. '
                'Reserve each stable attempt ID before dispatch. Verify exact transmitted wire and seal raw response, '
                'provider usage, timing, verdict and receipt hash. Preserve failed attempts and replay without redispatch.'}


def verify_pilot_file(path: Path, plan: dict) -> str:
    """Verify the serialized commitment, including the order of each wire body."""
    raw = path.read_bytes()
    expected = (json.dumps(plan, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()
    if raw != expected:
        raise ValueError('Frozen no-echo pilot commitments differ')
    return checksum(raw)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'custody', 'task-root', 'pricing'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path)
    mode.add_argument('--verify', type=Path)
    args = parser.parse_args()
    plan = freeze_no_echo_pilot(args.root, args.custody, args.task_root, Pricing.model_validate_json(args.pricing.read_bytes()))
    path = args.output or args.verify
    if args.output:
        write_json_once(path, plan)
    print(json.dumps({'path': str(path), 'sha256': verify_pilot_file(path, plan),
                      'attempts': plan['maximum_attempts'], 'usd_ceiling': plan['proposed_usd_ceiling']}))


if __name__ == '__main__':
    main()
